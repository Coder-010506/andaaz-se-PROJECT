"""Sample cooking video frames and align them with timestamped narration."""
import json
import os
import re
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

import boto3
import cv2

from agents import PROVIDER, extract_recipe, summarize_audio, summarize_video
from storage import BUCKET, DATA, REGION, store


def parse_transcript(text):
    lines = []
    for line in text.splitlines():
        match = re.match(r"^\s*(?:\[)?(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:\])?\s*[-–]?\s*(.+)$", line)
        if not match:
            if line.strip():
                raise ValueError("Use a timestamp at the start of each transcript line, such as 00:20 Add onions.")
            continue
        hour, minute, second, content = match.groups()
        timestamp = int(hour or 0) * 3600 + int(minute) * 60 + int(second)
        lines.append({"timestamp": timestamp, "text": content.strip()})
    return sorted(lines, key=lambda row: row["timestamp"])


def transcribe_local(path):
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("Local transcription needs faster-whisper. Install backend requirements and retry.") from exc
    model_name = os.getenv("WHISPER_MODEL", "base")
    device = os.getenv("WHISPER_DEVICE", "cpu")
    compute_type = os.getenv("WHISPER_COMPUTE_TYPE", "int8" if device == "cpu" else "float16")
    language = os.getenv("WHISPER_LANGUAGE", "").strip() or None
    model = WhisperModel(model_name, device=device, compute_type=compute_type)
    segments, _ = model.transcribe(str(path), beam_size=5, vad_filter=True, language=language)
    lines = [{"timestamp": float(segment.start), "text": segment.text.strip()}
             for segment in segments if segment.text.strip()]
    if not lines:
        raise ValueError("No speech was detected. Add a timed transcript and try again.")
    return lines


def transcribe_audio_upload(data, filename):
    suffix = Path(filename or "").suffix.lower()
    if suffix not in {".wav", ".mp3", ".m4a", ".webm", ".mp4", ".ogg", ".flac"}:
        raise ValueError("Upload a WAV, MP3, M4A, WebM, OGG, or FLAC audio recording.")
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temp:
            temp.write(data)
            temp_path = Path(temp.name)
        lines = transcribe_local(temp_path)
        return " ".join(line["text"] for line in lines)
    finally:
        if temp_path:
            temp_path.unlink(missing_ok=True)


def transcribe(key, extension, path):
    provider = os.getenv("TRANSCRIBE_PROVIDER", "local").strip().lower()
    if provider == "local":
        return transcribe_local(path)
    if provider != "aws":
        raise ValueError("TRANSCRIBE_PROVIDER must be 'local' or 'aws'.")
    if not BUCKET:
        raise ValueError("Provide a timed transcript, enable local transcription, or configure an S3 bucket for Amazon Transcribe.")
    client = boto3.client("transcribe", region_name=REGION)
    name = "andaaz-" + uuid.uuid4().hex
    client.start_transcription_job(
        TranscriptionJobName=name,
        Media={"MediaFileUri": f"s3://{BUCKET}/{key}"},
        MediaFormat=extension,
        LanguageCode=os.getenv("TRANSCRIBE_LANGUAGE", "en-US"),
    )
    for _ in range(360):
        job = client.get_transcription_job(TranscriptionJobName=name)["TranscriptionJob"]
        if job["TranscriptionJobStatus"] == "FAILED":
            raise RuntimeError("Amazon Transcribe could not process the video.")
        if job["TranscriptionJobStatus"] == "COMPLETED":
            with urllib.request.urlopen(job["Transcript"]["TranscriptFileUri"], timeout=30) as response:
                data = json.load(response)
            items = data["results"].get("items", [])
            lines, words, start = [], [], 0.0
            for item in items:
                word = item["alternatives"][0]["content"]
                if item["type"] == "pronunciation":
                    if not words:
                        start = float(item.get("start_time", 0))
                    words.append(word)
                elif words:
                    words[-1] += word
                    if word in ".!?":
                        lines.append({"timestamp": start, "text": " ".join(words)})
                        words = []
            if words:
                lines.append({"timestamp": start, "text": " ".join(words)})
            return lines
        time.sleep(5)
    raise RuntimeError("Transcription timed out. Try a shorter video or supply a timed transcript.")


def sample_frames(path, job_id):
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise ValueError("The video could not be opened. Try an MP4 or WebM file.")
        fps = capture.get(cv2.CAP_PROP_FPS) or 25
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if count < 1:
            raise ValueError("No video frames were found.")
        frame_limit = 3 if PROVIDER == "groq" else 8
        indices = sorted({round(i * (count - 1) / min(frame_limit - 1, count - 1)) for i in range(min(frame_limit, count))}) if count > 1 else [0]
        frames = []
        for index in indices:
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, image = capture.read()
            if not ok:
                continue
            height, width = image.shape[:2]
            if width > 800:
                image = cv2.resize(image, (800, max(1, round(height * 800 / width))))
            ok, encoded = cv2.imencode(".jpg", image)
            if not ok:
                continue
            data = encoded.tobytes()
            number = len(frames)
            ref = store.save_media(f"{job_id}/frame-{number}.jpg", data, "image/jpeg")
            frames.append({"index": number, "timestamp": round(index / fps, 2), "bytes": data, "url": ref})
        if not frames:
            raise ValueError("No readable frames were found.")
        return frames
    finally:
        capture.release()


def process_video(job_id, title, path, extension, taste_preferences="", target_servings=4):
    key = "job#" + job_id
    try:
        store.put(key, {"id": job_id, "status": "transcribing", "progress": "Transcribing the uploaded video."})
        lines = transcribe(f"{job_id}/source.{extension}", extension, path)
        if not lines:
            raise ValueError("The transcript contains no narration.")
        narration = "\n".join(f"{line['timestamp']:.1f}s: {line['text']}" for line in lines)
        store.put(key, {"id": job_id, "status": "capturing_frames", "progress": "Capturing screenshots for recipe analysis."})
        frames = sample_frames(path, job_id)
        for frame in frames:
            nearest = min(lines, key=lambda line: abs(line["timestamp"] - frame["timestamp"]))
            frame["narration"] = nearest["text"]
        provider_name = "Gemini" if PROVIDER == "google" else "Groq"
        store.put(key, {"id": job_id, "status": "summarizing", "progress": f"{provider_name} is summarizing the transcript and screenshots."})
        summary = summarize_video(title, narration, frames)
        store.put(key, {"id": job_id, "status": "building_recipe", "progress": f"Strands is preparing steps for {target_servings} servings."})
        recipe = extract_recipe(title, narration, summary, frames, target_servings, taste_preferences)
        for step in recipe["steps"]:
            index = step.pop("frame_index", None)
            if index is not None and index < len(frames):
                step["reference"] = frames[index]["url"]
                step["timestamp"] = frames[index]["timestamp"]
        recipe.update({"id": job_id, "title": title, "source": "Video import",
                       "transcript": narration,
                       "transcript_lines": lines,
                       "taste_preferences": taste_preferences,
                       "image": frames[len(frames) // 2]["url"], "order": time.time(),
                       "video": f"/api/media/{job_id}/source.{extension}"})
        store.put("recipe#" + job_id, recipe)
        store.put(key, {"id": job_id, "status": "completed", "recipe_id": job_id})
    except Exception as exc:
        store.put(key, {"id": job_id, "status": "failed", "error": str(exc)})


def process_audio(job_id, title, path, extension, taste_preferences="", target_servings=4):
    key = "job#" + job_id
    try:
        store.put(key, {"id": job_id, "status": "transcribing", "progress": "Transcribing the uploaded audio."})
        lines = transcribe_local(path)
        if not lines:
            raise ValueError("The audio contains no narration.")
        narration = "\n".join(f"{line['timestamp']:.1f}s: {line['text']}" for line in lines)
        provider_name = "Gemini" if PROVIDER == "google" else "Groq"
        store.put(key, {"id": job_id, "status": "summarizing", "progress": f"{provider_name} is organizing the spoken recipe."})
        summary = summarize_audio(title, narration)
        store.put(key, {"id": job_id, "status": "building_recipe", "progress": f"Strands is preparing steps for {target_servings} servings."})
        recipe = extract_recipe(title, narration, summary, [], target_servings, taste_preferences)
        for step in recipe["steps"]:
            step.pop("frame_index", None)
        recipe.update({"id": job_id, "title": title, "source": "Audio import",
                       "transcript": narration, "transcript_lines": lines,
                       "taste_preferences": taste_preferences, "image": "/images/indian.jpg",
                       "order": time.time(), "audio": f"/api/media/{job_id}/source.{extension}"})
        store.put("recipe#" + job_id, recipe)
        store.put(key, {"id": job_id, "status": "completed", "recipe_id": job_id})
    except Exception as exc:
        store.put(key, {"id": job_id, "status": "failed", "error": str(exc)})
