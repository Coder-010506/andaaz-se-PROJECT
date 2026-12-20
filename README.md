# Andaaz Se

**Preserve the recipe. Pass on the instinct.**

Andaaz Se turns family cooking videos and audio recordings into editable, serving-sized recipes and guided cooking steps. The React/TypeScript/Vite frontend talks to a FastAPI backend. Strands agents use Gemini to summarize narration and reconstruct recipes; Groq powers ingredient image recognition and optional cooking-step checks.

## Features

- Import local MP4, WebM, MOV video or supported audio files; no URL import is supported.
- Upload recipe media to S3, run Amazon Transcribe, retain timestamped transcript segments, and pass the transcript plus sampled video frames to Strands + Gemini.
- Edit recipes, save clarifications, scale ingredient quantities to servings, and recalculate imported recipes.
- Guided cooking mode with step timers, voice commands, read aloud, optional progress photos/audio, and Groq checks.
- Ingredient image recognition with Groq; PDF recipe export and starter recipes.
- Persistent DynamoDB storage or local SQLite fallback.

## AWS configuration

Copy `backend/.env.example` to `backend/.env` and configure your own resources. The example uses region `ap-south-1` and bucket `andaaz-se-jagriti`; verify these belong to your account. Do not commit `.env` or credentials.

The app uses boto3's standard credential chain. Use an AWS CLI profile (`aws configure --profile <profile>` and set `AWS_PROFILE`) or an IAM role/environment credentials. The app does not create AWS resources or alter policies.

Set `AWS_REGION`, `ANDAAZ_S3_BUCKET`, `TRANSCRIBE_PROVIDER=aws`, and `TRANSCRIBE_LANGUAGE=en-US`. Optional settings are `ANDAAZ_S3_EXPECTED_BUCKET_OWNER` and `ANDAAZ_DYNAMODB_TABLE`. Configure `GEMINI_API_KEY`, `GEMINI_MODEL_ID`, and `STRANDS_PROVIDER=google` for recipe reconstruction; configure `GROQ_API_KEY` and `GROQ_MODEL_ID` for ingredient recognition and cooking checks.

The backend identity needs `s3:PutObject` for media and frames, `s3:GetObject` when reading media from S3, and `s3:DeleteObject` for temporary cooking-note cleanup. It needs `transcribe:StartTranscriptionJob` and `transcribe:GetTranscriptionJob`. Amazon Transcribe must be allowed to read source objects from the bucket. DynamoDB requires `dynamodb:GetItem`, `dynamodb:PutItem`, and `dynamodb:Scan` on the configured table.

`backend/storage.py` expects one table with string partition key `pk`, no sort key, and a `data` string containing JSON. Recipe keys are `recipe#<id>` and job keys are `job#<id>`. This does not match a four-table CloudFormation schema unless one table independently has this shape. The app does not create or migrate tables. With no table configured, SQLite provides local persistence.

## Install and run

Requirements: Python 3.10+, Node.js 20+.

```powershell
cd frontend
npm install
cd ../backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Set `backend/.env`, then start the API:

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8002
```

In another terminal run `cd frontend` and `npm run dev`; open http://localhost:4178. The frontend proxies requests to port 8002.

## Transcription workflow

The frontend uploads a local video or audio file to FastAPI. `Store.save_media()` uploads it to S3. The backend starts Amazon Transcribe with the object's `s3://` URI and polls queued/in-progress jobs until completion or failure. It retrieves the completed transcript JSON and preserves timestamped segments. For video, OpenCV samples frames; timestamped narration and frames flow through the existing Strands + Gemini summary and recipe reconstruction. Audio recipe imports use the same path. Cooking-step audio notes use a unique temporary S3 key and are deleted after transcription succeeds or fails.

Imports run as FastAPI background tasks in the API process, so a process restart can interrupt a job. AWS and model API usage can incur charges.

## Checks

```powershell
cd backend
python -m compileall .
python -m unittest discover -s tests
cd ../frontend
npm run build
```

Backend tests mock AWS/network calls and do not verify live AWS access.

## Ingredient scanner

Ingredient recognition sends submitted images to Groq vision and constrains results to supported produce, spices, and pantry labels. It can return no match for unclear or mixed images. Keep provider keys server-side and out of source control.
