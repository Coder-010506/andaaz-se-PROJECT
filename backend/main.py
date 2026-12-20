"""FastAPI entry point for Andaaz Se."""
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import json
import mimetypes
import os
import time
import uuid

import cv2
import numpy as np
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

import agents
from ingredient_model import MODEL_ID as INGREDIENT_MODEL_ID, SUPPORTED_LABELS
from storage import BUCKET, seed, store
from video import process_audio, process_video, transcribe_audio_upload

app = FastAPI(title="Andaaz Se", version="1.0.0")
seed()


class Clarification(BaseModel):
    text: str = Field(min_length=1, max_length=1500)


class Question(BaseModel):
    recipe_id: str
    step: int = Field(ge=0)
    servings: int = Field(ge=1, le=40)
    question: str = Field(min_length=1, max_length=2000)


class ServingScale(BaseModel):
    servings: int = Field(ge=1, le=40)


class EditedIngredient(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    amount: float | None = Field(default=None, ge=0)
    unit: str = Field(min_length=1, max_length=40)


class EditedStep(BaseModel):
    text: str = Field(min_length=1, max_length=3000)


class RecipeEdit(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    servings: int = Field(ge=1, le=40)
    minutes: int = Field(ge=1, le=1440)
    ingredients: list[EditedIngredient] = Field(min_length=1)
    steps: list[EditedStep] = Field(min_length=1)
    questions: list[str] = Field(default_factory=list)


def recipe_for(recipe_id):
    recipe = store.get("recipe#" + recipe_id)
    if not recipe:
        raise HTTPException(404, "Recipe not found.")
    return recipe


async def image_bytes(file):
    raw = await file.read(12_000_001)
    if len(raw) > 12_000_000:
        raise HTTPException(413, "Please choose an image smaller than 12 MB.")
    image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(400, "Please choose a readable image.")
    return image


@app.get("/api/status")
def status():
    return {"storage": "DynamoDB" if store.table else "Local",
            "agents_enabled": agents.AGENT_ENABLED,
            "agent_provider": agents.PROVIDER,
            "ingredient_model_ready": bool(os.getenv("GROQ_API_KEY", "").strip()),
            "ingredient_model": INGREDIENT_MODEL_ID, "supported_ingredients": SUPPORTED_LABELS,
            "transcription_provider": os.getenv("TRANSCRIBE_PROVIDER", "aws").strip().lower(),
            "transcription_enabled": os.getenv("TRANSCRIBE_PROVIDER", "aws").strip().lower() == "aws" and bool(BUCKET)}


@app.get("/api/recipes")
def recipes():
    result = [item for _, item in store.list("recipe#")]
    return sorted(result, key=lambda item: item.get("order", 0))


@app.get("/api/recipes/{recipe_id}")
def recipe_detail(recipe_id: str):
    return recipe_for(recipe_id)


@app.post("/api/recipes/{recipe_id}/clarifications")
def clarify(recipe_id: str, body: Clarification):
    recipe = recipe_for(recipe_id)
    recipe.setdefault("clarifications", []).append(body.text.strip())
    store.put("recipe#" + recipe_id, recipe)
    return {"saved": True}


@app.put("/api/recipes/{recipe_id}")
def edit_recipe(recipe_id: str, body: RecipeEdit):
    recipe = recipe_for(recipe_id)
    previous = recipe["steps"]
    steps = []
    for index, step in enumerate(body.steps):
        if index < len(previous) and previous[index]["text"] == step.text:
            steps.append(previous[index])
        else:
            steps.append(step.model_dump())
    recipe.update({"title": body.title, "servings": body.servings, "minutes": body.minutes,
                   "ingredients": [item.model_dump() for item in body.ingredients],
                   "steps": steps, "questions": body.questions})
    store.put("recipe#" + recipe_id, recipe)
    return {"saved": True}


@app.post("/api/recipes/{recipe_id}/scale")
def scale_recipe(recipe_id: str, body: ServingScale):
    recipe = recipe_for(recipe_id)
    if recipe.get("source") != "Video import":
        raise HTTPException(400, "Serving recalculation with Gemini is available for imported video recipes.")
    if not agents.AGENT_ENABLED:
        raise HTTPException(503, "Configure Gemini for Strands recipe generation.")
    transcript = recipe.get("transcript", "")
    summary = recipe.get("summary", "")
    if not transcript or not summary:
        raise HTTPException(400, "This saved recipe is missing its source transcript. Re-import the video to recalculate it.")
    frames = []
    for step in recipe.get("steps", []):
        if step.get("reference"):
            frames.append({"index": len(frames), "timestamp": float(step.get("timestamp") or 0),
                           "url": step["reference"]})
    try:
        generated = agents.extract_recipe(recipe["title"], transcript, summary, frames,
                                          body.servings, recipe.get("taste_preferences", ""))
        for step in generated["steps"]:
            frame_index = step.pop("frame_index", None)
            if frame_index is not None and 0 <= frame_index < len(frames):
                step["reference"] = frames[frame_index]["url"]
                step["timestamp"] = frames[frame_index]["timestamp"]
        recipe.update(generated)
        recipe["servings"] = body.servings
        store.put("recipe#" + recipe_id, recipe)
        return {"saved": True, "servings": body.servings}
    except Exception as exc:
        raise HTTPException(502, "Gemini could not recalculate this recipe. Please retry.") from exc


@app.post("/api/recipes/{recipe_id}/timings")
def estimate_recipe_timings(recipe_id: str):
    recipe = recipe_for(recipe_id)
    steps = recipe.get("steps", [])
    if all("timer_seconds" in step for step in steps):
        return {"steps": steps}
    if not agents.AGENT_ENABLED:
        raise HTTPException(503, "Configure the Strands recipe provider to estimate dish-specific step timers.")
    try:
        timings = agents.estimate_step_timers(recipe)
        for step, timing in zip(steps, timings):
            step["timer_seconds"] = timing.get("timer_seconds")
            step["timer_cue"] = timing.get("timer_cue")
        store.put("recipe#" + recipe_id, recipe)
        return {"steps": steps}
    except Exception as exc:
        raise HTTPException(502, "Could not estimate timers for this recipe. Retry when the recipe provider is available.") from exc


@app.post("/api/recipes/import", status_code=202)
async def import_video(background: BackgroundTasks, video: UploadFile = File(...),
                       title: str = Form(...), taste_preferences: str = Form("", max_length=1500),
                       target_servings: int = Form(4)):
    if not agents.AGENT_ENABLED:
        raise HTTPException(503, "Configure the selected Strands model provider and credentials to import videos.")
    if not title.strip():
        raise HTTPException(422, "Enter a recipe name.")
    if not 1 <= target_servings <= 40:
        raise HTTPException(422, "Choose between 1 and 40 servings.")
    transcription_provider = os.getenv("TRANSCRIBE_PROVIDER", "aws").strip().lower()
    if transcription_provider != "aws":
        raise HTTPException(400, "TRANSCRIBE_PROVIDER must be aws.")
    if not BUCKET or not store.s3:
        raise HTTPException(400, "Amazon Transcribe requires an S3 bucket. Configure ANDAAZ_S3_BUCKET and AWS credentials to use Amazon Transcribe.")
    extension = Path(video.filename or "").suffix.lower().lstrip(".")
    if extension not in {"mp4", "webm", "mov"}:
        raise HTTPException(400, "Choose an MP4, WebM or MOV video.")
    content = await video.read(200_000_001)
    if len(content) > 200_000_000 or not content:
        raise HTTPException(413, "Choose a non-empty video smaller than 200 MB.")
    job_id = uuid.uuid4().hex
    key = f"{job_id}/source.{extension}"
    try:
        store.save_media(key, content, video.content_type or "application/octet-stream")
    except Exception as exc:
        raise HTTPException(502, "Could not upload the video to the configured S3 bucket.") from exc
    path = Path(__file__).parent / "data" / "media" / key
    job = {"id": job_id, "status": "queued", "progress": "Video saved. Preparing transcription."}
    store.put("job#" + job_id, job)
    background.add_task(process_video, job_id, title.strip(), path, extension, taste_preferences.strip(), target_servings)
    return job


@app.post("/api/recipes/import-audio", status_code=202)
async def import_audio(background: BackgroundTasks, audio: UploadFile = File(...),
                       title: str = Form(...), taste_preferences: str = Form("", max_length=1500),
                       target_servings: int = Form(4)):
    if not agents.AGENT_ENABLED:
        raise HTTPException(503, "Configure the selected Strands provider and credentials to import audio recipes.")
    if not title.strip():
        raise HTTPException(422, "Enter a recipe name.")
    if not 1 <= target_servings <= 40:
        raise HTTPException(422, "Choose between 1 and 40 servings.")
    if os.getenv("TRANSCRIBE_PROVIDER", "aws").strip().lower() != "aws" or not BUCKET or not store.s3:
        raise HTTPException(400, "Audio imports require TRANSCRIBE_PROVIDER=aws and a configured ANDAAZ_S3_BUCKET.")
    extension = Path(audio.filename or "").suffix.lower().lstrip(".")
    if extension not in {"wav", "mp3", "m4a", "webm", "ogg", "flac"}:
        raise HTTPException(400, "Choose a WAV, MP3, M4A, WebM, OGG, or FLAC audio file.")
    content = await audio.read(25_000_001)
    if len(content) > 25_000_000 or not content:
        raise HTTPException(413, "Choose a non-empty audio recording smaller than 25 MB.")
    job_id = uuid.uuid4().hex
    key = f"{job_id}/source.{extension}"
    try:
        store.save_media(key, content, audio.content_type or "application/octet-stream")
    except Exception as exc:
        raise HTTPException(502, "Could not upload the audio to the configured S3 bucket.") from exc
    path = Path(__file__).parent / "data" / "media" / key
    job = {"id": job_id, "status": "queued", "progress": "Audio saved. Preparing transcription."}
    store.put("job#" + job_id, job)
    background.add_task(process_audio, job_id, title.strip(), path, extension, taste_preferences.strip(), target_servings)
    return job


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = store.get("job#" + job_id)
    if not job:
        raise HTTPException(404, "Import job not found.")
    return job


@app.post("/api/ask")
def ask(body: Question):
    recipe = recipe_for(body.recipe_id)
    if body.step >= len(recipe["steps"]):
        raise HTTPException(400, "This cooking step does not exist.")
    if not agents.GROQ_ENABLED:
        raise HTTPException(503, "Configure GROQ_API_KEY to use step-by-step cooking checks.")
    try:
        return {"answer": agents.answer_question(recipe, body.step, body.servings, body.question)}
    except Exception as exc:
        raise HTTPException(502, "The cooking agents could not complete the request. Check the selected model provider and its credentials.") from exc


@app.post("/api/check-step")
async def check_step(recipe_id: str = Form(...), step: int = Form(...), servings: int = Form(...),
                     flame: str = Form("unsure"), question: str = Form(""),
                     photo: UploadFile | None = File(default=None), audio: UploadFile | None = File(default=None)):
    if not agents.GROQ_ENABLED:
        raise HTTPException(503, "Configure GROQ_API_KEY to use step checks.")
    recipe = recipe_for(recipe_id)
    if step < 0 or step >= len(recipe["steps"]):
        raise HTTPException(400, "This cooking step does not exist.")
    if not 1 <= servings <= 40:
        raise HTTPException(422, "Choose between 1 and 40 servings.")
    report = [f"Current flame setting selected by the cook: {flame}."]
    if question.strip():
        report.append("Cook's report: " + question.strip())
    audio_transcript = ""
    if audio:
        raw_audio = await audio.read(25_000_001)
        if len(raw_audio) > 25_000_000:
            raise HTTPException(413, "Please choose an audio recording smaller than 25 MB.")
        try:
            audio_transcript = transcribe_audio_upload(raw_audio, audio.filename or "")
            report.append("Cook's spoken report: " + audio_transcript)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(502, "The audio note could not be transcribed by Amazon Transcribe.") from exc
    photo_bytes = None
    if photo:
        decoded = await image_bytes(photo)
        ok, encoded = cv2.imencode(".jpg", decoded, [cv2.IMWRITE_JPEG_QUALITY, 82])
        if not ok:
            raise HTTPException(400, "The cooking photo could not be prepared.")
        photo_bytes = encoded.tobytes()
    if flame == "unsure" and not question.strip() and not audio_transcript and not photo_bytes:
        raise HTTPException(422, "Choose a flame setting or describe what you observed to check this step.")
    try:
        answer = agents.answer_question(recipe, step, servings, "\n".join(report), photo_bytes)
        return {"answer": answer, "audio_transcript": audio_transcript}
    except Exception as exc:
        raise HTTPException(502, "Groq could not check this cooking step. Check the Groq API configuration and retry.") from exc


@app.post("/api/ingredients/identify")
async def identify(image: UploadFile = File(...)):
    if not os.getenv("GROQ_API_KEY", "").strip():
        raise HTTPException(503, "Set GROQ_API_KEY in backend/.env to use ingredient recognition.")
    decoded = await image_bytes(image)
    try:
        predictions = agents.recognize_ingredient(decoded)
        return {"predictions": predictions[:3]}
    except Exception as exc:
        # Preserve the provider's actionable error (for example, an invalid model
        # or quota response) while ensuring credentials never reach the browser.
        api_key = os.getenv("GROQ_API_KEY", "").strip()
        detail = str(exc).replace(api_key, "[redacted]") if api_key else str(exc)
        detail = " ".join(detail.split())[:320]
        message = f"Ingredient recognition failed: {detail}" if detail else "Ingredient recognition failed. Check the backend log and Groq configuration."
        raise HTTPException(502, message) from exc


@app.get("/api/media/{key:path}")
def media(key: str):
    try:
        content = store.read_media(key)
    except Exception as exc:
        raise HTTPException(404, "Media not found.") from exc
    return Response(content, media_type=mimetypes.guess_type(key)[0] or "application/octet-stream")
