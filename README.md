# Andaaz Se

**Preserve the recipe. Pass on the instinct.**

Andaaz Se is an English-language cooking studio for turning family cooking videos and audio recordings into editable, serving-sized recipes. It helps a cook follow one step at a time, use ingredient quantities adapted to the requested servings, and ask for a quick check while cooking.

## Project overview

The workspace has four main areas:

- **Overview:** project introduction, featured recipe, and recent saved recipes.
- **Recipe library:** search, open, edit, scale, and print saved recipes.
- **Cook along:** one active recipe session with guided steps, timers, read aloud, voice commands, and step checks.
- **Ingredient scanner:** upload or capture one ingredient photo and see likely supported matches.

The site is responsive and the interface is English-only. Transcripts can retain the language spoken in the source recording.

## Implemented features

### Recipe import

- Import a cooking video (MP4, WebM, MOV; up to 200 MB) or an audio recording (WAV, MP3, M4A, WebM, OGG, FLAC; up to 25 MB).
- Enter the recipe name, desired serving count, and optional taste changes.
- Local faster-whisper transcribes both upload types by default. Its model downloads on first use.
- Video imports also sample a small number of screenshots with OpenCV. Recipe agents receive the transcript and sampled images as context.
- Audio imports use spoken evidence only.
- Strands agents organize the evidence, extract a recipe, estimate quantities for the requested servings, and generate cooking steps.
- The original media, transcript, and generated recipe are saved to the recipe library.

### Recipe and cooking workflow

- Edit recipe title, serving count, duration, ingredients, and steps.
- Adjust serving quantities in the recipe view. Imported video recipes can ask Gemini through Strands to recalculate the full ingredient list.
- Save a recipe as a PDF using the browser print dialog.
- Start a Cook along session from a recipe. The active session is kept in browser storage and displays one step at a time.
- Step timers are requested from a Strands timer-planning agent. It considers the dish, ingredients, servings, and step text, then returns a suggested duration and a cue to check. Timers are reminders, not proof of doneness. Some steps do not need a timer.
- Read steps aloud using the browser speech synthesis API. Browser speech recognition supports commands such as “next step”, “repeat”, “pause”, and “resume”. Turning voice commands on also reads the current step.
- Check a step with Groq by selecting the reported flame setting and optionally adding a text note, cooking photo, or uploaded audio note. Audio notes are transcribed locally. The response is intended to be brief and give a flame verdict, next action, and cue.

### Ingredient scanner

- Captures or uploads a single image and sends it to Groq vision.
- Returns up to three relative visual matches from a supported ingredient list covering fruits, vegetables, spices, and pantry items.
- Powder results can include a short clue about visible color and texture. Coffee and tea powder may be shown as close alternatives when their appearance overlaps.
- The scanner is not a custom-trained classifier. Results are visual matches, not guaranteed identification. Salt, sugar, oils, mixtures, and visually similar powders may be ambiguous.

## Architecture

```text
React + TypeScript (Vite)
          |
          | /api proxy
          v
FastAPI backend
  |-- Strands + Gemini: video/audio understanding, recipe extraction, scaling, timers
  |-- Strands + Groq: cooking step checks
  |-- Groq vision API: ingredient scanner
  |-- faster-whisper: local video/audio transcription
  |-- OpenCV: video frame sampling and image preparation
  |-- SQLite or DynamoDB: recipe, job, and clarification records
  `-- Local media files, optionally mirrored to Amazon S3
```

### Multi-agent mode

Andaaz Se uses a **specialized multi-agent workflow built with AWS Strands Agents**. The FastAPI backend sequences the relevant agent calls for each task: video or audio understanding feeds recipe extraction, and separate calls plan cooking timers or check a live step. The agents share recipe evidence through backend requests; this is not one autonomous agent swarm or a separately implemented orchestrator agent.

The configured Strands provider is selected with `STRANDS_PROVIDER` (`google` or `groq`). The default sample configuration is Gemini. Step checks use a Strands agent configured with Groq. Ingredient recognition calls Groq vision directly; the scanner is not a Strands agent.

### Strands agent responsibilities

| Agent | Work |
| --- | --- |
| Video understanding | Summarizes timestamped narration and sampled screenshots, keeping uncertainty visible. |
| Audio understanding | Organizes a spoken recipe transcript without claiming visual evidence. |
| Recipe extraction | Builds the editable recipe, target serving quantities, and ordered steps. |
| Step timer planner | Suggests per-step timer durations and check cues. |
| Cooking step checker | Compares the current written step with the cook’s report and optional photo. |

## Video reference limits

The app keeps the uploaded video available for playback and can show sampled reference screenshots. It does **not** continuously track the cook or reliably seek to the exact video moment for every generated step. Per-step timestamp jump controls were removed because the alignment was unreliable. A photo in Cook along is checked against the current written step; it is not a guaranteed visual comparison with the original video.

## Technology

- Frontend: React 18, TypeScript, Vite, Lucide icons
- API: Python, FastAPI, Uvicorn
- Agents: AWS Strands Agents SDK with Gemini or Groq provider configuration
- Transcription: faster-whisper locally; optional Amazon Transcribe for video uploads
- Vision and image preparation: Groq vision API, OpenCV, NumPy
- Persistence: SQLite locally or DynamoDB when configured
- Media: local files and optional Amazon S3
- Browser features: Web Speech API for read aloud/commands; browser print for PDF

## Run locally

Requirements: Node.js 20+ and Python 3.10+.

### 1. Install frontend dependencies

From the project root:

```powershell
cd frontend
npm install
```

### 2. Install backend dependencies

```powershell
cd ..\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `backend/.env` and provide the model keys needed for the features you want. Never commit `.env` or put provider keys in frontend files.

### 3. Start the backend

From `backend`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8002
```

### 4. Start the frontend

In a second terminal:

```powershell
cd frontend
npm run dev
```

Open [http://localhost:4178](http://localhost:4178). Vite proxies `/api` requests to `http://127.0.0.1:8002`. Keep both processes running. If the backend cannot reach a configured DynamoDB table during startup, check AWS credentials, network access, region, and table permissions.

## Configuration

Copy `backend/.env.example` to `backend/.env` and set only the values needed for your setup.

| Variable | Purpose |
| --- | --- |
| `STRANDS_PROVIDER` | Recipe agent provider: `google` or `groq`. Defaults to `google`. |
| `STRANDS_MODEL_ID` | Optional model override for the selected Strands provider. |
| `GEMINI_API_KEY` | Enables recipe understanding, extraction, scaling, and timer planning when Google is selected. |
| `GEMINI_MODEL_ID` | Gemini model fallback when `STRANDS_MODEL_ID` is empty. |
| `GROQ_API_KEY` | Enables ingredient recognition and cooking step checks; also required if Groq is selected as the Strands provider. |
| `GROQ_MODEL_ID` | Groq model used for vision and Groq-backed agent calls. |
| `TRANSCRIBE_PROVIDER` | `local` uses faster-whisper. `aws` selects Amazon Transcribe for video imports. Audio imports and audio notes use local faster-whisper. |
| `WHISPER_MODEL` | faster-whisper model name; default is `base`. |
| `WHISPER_DEVICE` | Inference device; default is `cpu`. |
| `WHISPER_COMPUTE_TYPE` | faster-whisper compute type; default is `int8` on CPU. |
| `WHISPER_LANGUAGE` | Optional language hint. Empty means automatic detection. |
| `AWS_REGION` | AWS region for DynamoDB, S3, and optional Transcribe. |
| `ANDAAZ_DYNAMODB_TABLE` | Optional DynamoDB table name. The table must have a string partition key named `pk`. If empty, the app uses SQLite. |
| `ANDAAZ_S3_BUCKET` | Optional S3 bucket for uploaded media and sampled frames. |
| `ANDAAZ_S3_EXPECTED_BUCKET_OWNER` | Optional AWS account ID check for S3 requests. |

AWS access uses the standard boto3 credential provider chain. DynamoDB/S3 features require suitable IAM permissions and network access. SQLite records are not automatically copied into DynamoDB. Media is saved under `backend/data/media`; when S3 is configured, the backend also uploads it there.

## API routes

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/status` | Reports configured storage, agents, scanner, and transcription status. |
| `GET` | `/api/recipes` | Lists saved recipes. |
| `GET` | `/api/recipes/{recipe_id}` | Gets one saved recipe. |
| `PUT` | `/api/recipes/{recipe_id}` | Saves recipe edits. |
| `POST` | `/api/recipes/{recipe_id}/clarifications` | Adds a creator clarification. |
| `POST` | `/api/recipes/{recipe_id}/scale` | Recalculates an imported video recipe for a serving count. |
| `POST` | `/api/recipes/{recipe_id}/timings` | Generates and saves step timer suggestions when needed. |
| `POST` | `/api/recipes/import` | Queues a video upload and recipe extraction job. |
| `POST` | `/api/recipes/import-audio` | Queues an audio upload and recipe extraction job. |
| `GET` | `/api/jobs/{job_id}` | Checks import job progress. |
| `POST` | `/api/ask` | Sends a text question about a recipe step to Groq. |
| `POST` | `/api/check-step` | Checks flame/report plus optional cooking photo or audio note. |
| `POST` | `/api/ingredients/identify` | Identifies likely supported ingredients in an image. |
| `GET` | `/api/media/{key}` | Serves saved media. |

## Source layout

```text
frontend/src/main.tsx       Main pages and UI flows
frontend/src/styles.css     Responsive styling and print layout
frontend/vite.config.ts     Dev server and API proxy
backend/main.py             FastAPI routes and request handling
backend/agents.py           Strands agents, recipe extraction, timers, step checks
backend/video.py            Transcription, frame sampling, video/audio import jobs
backend/ingredient_model.py Groq vision ingredient recognition
backend/storage.py          SQLite/DynamoDB and local/S3 media storage
backend/starter_recipes.json Initial recipe records
```

## Development checks

```powershell
cd frontend
npm run build
cd ..\backend
.\.venv\Scripts\python.exe -m py_compile agents.py main.py video.py ingredient_model.py
```

## Current limits

- Recipe quantities can be estimated when the source gives no measurements; review them and adjust to taste.
- Timer durations are suggestions for checking progress, not guarantees that food is ready.
- Sampled video frames do not provide continuous visual tracking or reliable exact step-to-timestamp navigation.
- Image recognition and cooking checks depend on their configured model providers and internet access.
- Browser speech recognition availability and voice quality depend on the browser and installed system voices.
- Video/audio import uses a background task in the API process. Restarting the backend can interrupt an import.
- Provider usage and AWS resources may incur charges. Amazon Transcribe is optional; local faster-whisper is the default.
