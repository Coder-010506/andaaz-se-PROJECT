"""Transcribe uploaded cooking media and build recipes from timestamped narration."""
import json
import os
import re
import time
import urllib.request
import uuid
from pathlib import Path

import boto3
import cv2

from agents import PROVIDER, extract_recipe, summarize_audio, summarize_video
from storage import BUCKET, DATA, REGION, store


def parse_transcribe_result(data):
    items = data.get("results", {}).get("items", [])
    lines, words, start = [], [], 0.0
    for item in items:
        if item.get("type") == "pronunciation":
            if not words:
                start = float(item.get("start_time", 0))
            words.append(item.get("alternatives", [{}])[0].get("content", ""))
        elif words:
            punctuation = item.get("alternatives", [{}])[0].get("content", "")
            if punctuation:
                words[-1] += punctuation
            lines.append({"timestamp": start, "text": " ".join(words)})
            words = []
    if words:
        lines.append({"timestamp": start, "text": " ".join(words)})
    return [line for line in lines if line["text"].strip()]


def parse_transcript(text):
    lines = []
    for line in text.splitlines():
        match = re.match(r"^\s*(?:\[)?(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:\])?\s*[-–]?\s*(.+)$", line)
        if not match:
            if line.strip():
                raise ValueError("Use a timestamp at the start of each transcript line, such as 00:20 Add onions.")
            continue
        hour, minute, second, content = match.groups()
        lines.append({"timestamp": int(hour or 0) * 3600 + int(minute) * 60 + int(second), "text": content.strip()})
    return sorted(lines, key=lambda row: row["timestamp"])


def transcribe(key, extension, path=None):
    provider = os.getenv("TRANSCRIBE_PROVIDER", "aws").strip().lower()
    if provider != "aws":
        raise ValueError("TRANSCRIBE_PROVIDER must be 'aws'.")
    if not BUCKET or not getattr(store, "s3", None):
        raise ValueError("Amazon Transcribe requires ANDAAZ_S3_BUCKET and configured AWS credentials.")
    client = boto3.client("transcribe", region_name=REGION)
    name = "andaaz-" + uuid.uuid4().hex
    try:
        client.start_transcription_job(TranscriptionJobName=name, Media={"MediaFileUri": f"s3://{BUCKET}/{key}"},
                                       MediaFormat=extension.lower().lstrip("."),
                                       LanguageCode=os.getenv("TRANSCRIBE_LANGUAGE", "en-US"))
        for _ in range(120):
            job = client.get_transcription_job(TranscriptionJobName=name).get("TranscriptionJob", {})
            status = job.get("TranscriptionJobStatus")
            if status == "FAILED":
                raise RuntimeError("Amazon Transcribe failed: " + job.get("FailureReason", "unknown service error"))
            if status == "COMPLETED":
                url = job.get("Transcript", {}).get("TranscriptFileUri")
                if not url:
                    raise RuntimeError("Amazon Transcribe completed without a transcript URL.")
                try:
                    with urllib.request.urlopen(url, timeout=30) as response:
                        lines = parse_transcribe_result(json.load(response))
                except Exception as exc:
                    raise RuntimeError("Could not retrieve the completed Amazon Transcribe transcript.") from exc
                if not lines:
                    raise ValueError("Amazon Transcribe returned no speech.")
                return lines
            if status not in {"QUEUED", "IN_PROGRESS"}:
                raise RuntimeError(f"Amazon Transcribe returned unexpected job status: {status or 'missing'}")
            time.sleep(5)
    except Exception as exc:
        if isinstance(exc, (RuntimeError, ValueError)):
            raise
        raise RuntimeError("Amazon Transcribe request failed. Check AWS credentials, permissions, and media format.") from exc
    raise RuntimeError("Transcription timed out while Amazon Transcribe was processing the media.")


def transcribe_audio_upload(data, filename):
    suffix = Path(filename or "").suffix.lower()
    formats = {".wav": "wav", ".mp3": "mp3", ".m4a": "mp4", ".mp4": "mp4", ".webm": "webm", ".ogg": "ogg", ".flac": "flac"}
    if suffix not in formats:
        raise ValueError("Upload a WAV, MP3, M4A, WebM, OGG, or FLAC audio recording.")
    if not BUCKET or not getattr(store, "s3", None):
        raise ValueError("Amazon Transcribe audio notes require ANDAAZ_S3_BUCKET and S3 access.")
    key = f"temporary/audio-notes/{uuid.uuid4().hex}{suffix}"
    try:
        store.save_media(key, data, "application/octet-stream")
        lines = transcribe(key, formats[suffix])
        return " ".join(line["text"] for line in lines)
    finally:
        try:
            store.s3.delete_object(Bucket=BUCKET, Key=key)
        except Exception:
            pass


def sample_frames(path, job_id):
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened(): raise ValueError("The video could not be opened.")
        fps = capture.get(cv2.CAP_PROP_FPS) or 25
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if count < 1: raise ValueError("No video frames were found.")
        indices = sorted({round(i * (count - 1) / min(7, count - 1)) for i in range(min(8, count))}) if count > 1 else [0]
        frames = []
        for index in indices:
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, image = capture.read()
            if not ok: continue
            h, w = image.shape[:2]
            if w > 800: image = cv2.resize(image, (800, max(1, round(h * 800 / w))))
            ok, encoded = cv2.imencode(".jpg", image)
            if not ok: continue
            data = encoded.tobytes(); number = len(frames)
            ref = store.save_media(f"{job_id}/frame-{number}.jpg", data, "image/jpeg")
            frames.append({"index": number, "timestamp": round(index / fps, 2), "bytes": data, "url": ref})
        if not frames: raise ValueError("No readable frames were found.")
        return frames
    finally:
        capture.release()


def process_video(job_id, title, path, extension, taste_preferences="", target_servings=4):
    key = "job#" + job_id
    try:
        store.put(key, {"id": job_id, "status": "transcribing", "progress": "Amazon Transcribe is processing the uploaded video."})
        lines = transcribe(f"{job_id}/source.{extension}", extension, path)
        narration = "\n".join(f"{line['timestamp']:.1f}s: {line['text']}" for line in lines)
        if not narration: raise ValueError("The transcript contains no narration.")
        store.put(key, {"id": job_id, "status": "capturing_frames", "progress": "Capturing screenshots for recipe analysis."})
        frames = sample_frames(path, job_id)
        for frame in frames: frame["narration"] = min(lines, key=lambda line: abs(line["timestamp"] - frame["timestamp"]))["text"]
        provider_name = "Gemini" if PROVIDER == "google" else "Groq"
        store.put(key, {"id": job_id, "status": "summarizing", "progress": f"{provider_name} is summarizing the transcript and screenshots."})
        summary = summarize_video(title, narration, frames)
        store.put(key, {"id": job_id, "status": "building_recipe", "progress": f"Strands is preparing steps for {target_servings} servings."})
        recipe = extract_recipe(title, narration, summary, frames, target_servings, taste_preferences)
        for step in recipe["steps"]:
            index = step.pop("frame_index", None)
            if index is not None and 0 <= index < len(frames): step.update(reference=frames[index]["url"], timestamp=frames[index]["timestamp"])
        recipe.update({"id": job_id, "title": title, "source": "Video import", "transcript": narration, "transcript_lines": lines,
                       "taste_preferences": taste_preferences, "image": frames[len(frames)//2]["url"], "order": time.time(),
                       "video": f"/api/media/{job_id}/source.{extension}"})
        store.put("recipe#" + job_id, recipe); store.put(key, {"id": job_id, "status": "completed", "recipe_id": job_id})
    except Exception as exc: store.put(key, {"id": job_id, "status": "failed", "error": str(exc)})


def process_audio(job_id, title, path, extension, taste_preferences="", target_servings=4):
    key = "job#" + job_id
    try:
        store.put(key, {"id": job_id, "status": "transcribing", "progress": "Amazon Transcribe is processing the uploaded audio."})
        lines = transcribe(f"{job_id}/source.{extension}", extension, path)
        narration = "\n".join(f"{line['timestamp']:.1f}s: {line['text']}" for line in lines)
        if not narration: raise ValueError("The audio contains no narration.")
        provider_name = "Gemini" if PROVIDER == "google" else "Groq"
        store.put(key, {"id": job_id, "status": "summarizing", "progress": f"{provider_name} is organizing the spoken recipe."})
        summary = summarize_audio(title, narration)
        store.put(key, {"id": job_id, "status": "building_recipe", "progress": f"Strands is preparing steps for {target_servings} servings."})
        recipe = extract_recipe(title, narration, summary, [], target_servings, taste_preferences)
        for step in recipe["steps"]: step.pop("frame_index", None)
        recipe.update({"id": job_id, "title": title, "source": "Audio import", "transcript": narration, "transcript_lines": lines,
                       "taste_preferences": taste_preferences, "image": "/images/indian.jpg", "order": time.time(), "audio": f"/api/media/{job_id}/source.{extension}"})
        store.put("recipe#" + job_id, recipe); store.put(key, {"id": job_id, "status": "completed", "recipe_id": job_id})
    except Exception as exc: store.put(key, {"id": job_id, "status": "failed", "error": str(exc)})
