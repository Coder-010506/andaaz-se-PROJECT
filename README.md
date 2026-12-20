**Demo video note:** We accidentally submitted the unrefined 4:30 video: [original submission](https://www.youtube.com/watch?v=HEU3cD1WYr8&feature=youtu.be). Please consider our edited version, which is within the three-minute limit: [shortened demo](https://youtu.be/cgP0XxIVh-8).
We put a lot of thought and effort into every step of building Andaaz Se, always asking whether it was working well and whether we should proceed. We accidentally uploaded an unrefined 4:30 recording first. We humbly ask you to consider this edited demo as our intended submission. Thank you for your time and consideration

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
- Video transcription supports Amazon Transcribe. In AWS mode, the video is stored in S3 and Amazon Transcribe processes it; local faster-whisper remains available as a fallback. Audio-only uploads and cooking audio notes use faster-whisper.
- Video imports also sample a small number of screenshots with OpenCV. Recipe agents receive the transcript and sampled images as context.
- Audio imports use spoken evidence only.
- Strands agents organize the evidence, extract a recipe, estimate quantities for the requested servings, and generate cooking steps.
- The original media, transcript, and generated recipe are saved to the recipe library.

### Recipe and cooking workflow

- Edit recipe title, serving count, duration, ingredients, and steps.
- Ingredient quantities use practical units: packaged foods as packs or sachets, cups for suitable household measures, and grams, milliliters, teaspoons, or tablespoons where appropriate. Serving changes scale these values.
- Each cooking step names the ingredients and amounts to add. The recipe view and Cook along show these in a highlighted “Add in this step” list.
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

```mermaid
flowchart TD
    UI[React + TypeScript app] --> API[FastAPI API]

    API -->|Cooking video| VTRANSCRIBE[Amazon Transcribe in AWS mode<br/>faster-whisper fallback]
    API -->|Cooking audio| ATRANSCRIBE[Transcribe speech with faster-whisper]
    API -->|Cooking video| FRAMES[OpenCV samples video frames]
    VTRANSCRIBE --> VU[Strands: Video Understanding Agent]
    FRAMES --> VU
    ATRANSCRIBE --> AU[Strands: Audio Understanding Agent]
    VU --> RE[Strands: Recipe Extraction Agent]
    AU --> RE
    RE -->|Structured recipe, servings, quantities, steps| STORE[(DynamoDB when configured<br/>SQLite fallback)]
    API -->|Video uploaded for AWS Transcribe| MEDIA[Amazon S3]
    API -->|Other media / local mode| LOCAL[Local media storage]

    STORE --> COOK[Recipe Library / Cook Along]
    COOK -->|Timers missing| TP[Strands: Step Timer Planner Agent]
    TP --> STORE
    COOK -->|Current step, flame, text, optional photo/audio note| CHECK[Strands: Cooking Step Checker Agent<br/>Groq provider]
    CHECK --> UI

    UI -->|Ingredient photo| VISION[Groq Vision API<br/>separate from Strands]
    VISION --> UI
```

The React app sends requests to FastAPI. For video imports in AWS mode, FastAPI uploads the video to S3 and starts an Amazon Transcribe job; faster-whisper is available as the local transcription path. OpenCV samples video frames for visual context. Audio-only imports and cooking audio notes use faster-whisper. FastAPI invokes the relevant Strands agents and saves recipes and related records to DynamoDB when a table is configured, with SQLite available as a local fallback. S3 is used for AWS video transcription and can also hold uploaded media when configured.

### Multi-agent mode

Andaaz Se uses a **multi-agent model built with AWS Strands Agents**. Each agent has one focused job and receives only the context needed for that job. FastAPI coordinates the sequence and passes outputs between agents; the agents are not running as an independent, simultaneous swarm and there is no separate orchestrator agent.

For a video import in AWS mode, Amazon Transcribe turns speech into a transcript from the video stored in S3, while OpenCV samples frames. The Video Understanding Agent combines the transcript and sampled frames into an evidence-based description. If local transcription is selected, faster-whisper supplies the video transcript instead. For an audio-only import, faster-whisper transcribes the recording and the Audio Understanding Agent organizes the transcript without making visual claims. Either path then supplies its transcript and understanding to the Recipe Extraction Agent, which produces the structured recipe for the requested servings and taste preferences. The recipe is saved to DynamoDB when configured, or to local SQLite otherwise, for the Recipe Library and Cook Along pages.

In Cook Along, the Step Timer Planner Agent is called when a step needs a suggested timer. When a cook asks for help, the Cooking Step Checker Agent receives the active recipe step, selected flame, written observation, and any attached cooking photo or audio note, then returns guidance for that step. Ingredient scanning follows a separate path: its image goes directly to Groq Vision, not to a Strands agent.

The configured Strands provider is selected with `STRANDS_PROVIDER` (`google` or `groq`). The default sample configuration is Gemini. Step checks use a Strands agent configured with Groq. Ingredient recognition calls Groq vision directly; the scanner is not a Strands agent.

### Strands agent responsibilities

| Agent                | Work                                                                                   |
| -------------------- | -------------------------------------------------------------------------------------- |
| Video understanding  | Summarizes timestamped narration and sampled screenshots, keeping uncertainty visible. |
| Audio understanding  | Organizes a spoken recipe transcript without claiming visual evidence.                 |
| Recipe extraction    | Builds the editable recipe, target serving quantities, and ordered steps.              |
| Step timer planner   | Suggests per-step timer durations and check cues.                                      |
| Cooking step checker | Compares the current written step with the cook’s report and optional photo.          |

## Technology

- Frontend: React 18, TypeScript, Vite, Lucide icons
- API: Python, FastAPI, Uvicorn
- Agents: AWS Strands Agents SDK with Gemini or Groq provider configuration
- Transcription: Amazon Transcribe for video uploads in AWS mode; faster-whisper for audio uploads/notes and as a local transcription path
- Vision and image preparation: Groq vision API, OpenCV, NumPy
- Persistence: DynamoDB when configured, with SQLite local fallback
- Media: Amazon S3 for AWS video transcription; local media storage is also supported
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

| Variable                            | Purpose                                                                                                                                                |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `STRANDS_PROVIDER`                | Recipe agent provider: `google` or `groq`. Defaults to `google`.                                                                                 |
| `STRANDS_MODEL_ID`                | Optional model override for the selected Strands provider.                                                                                             |
| `GEMINI_API_KEY`                  | Enables recipe understanding, extraction, scaling, and timer planning when Google is selected.                                                         |
| `GEMINI_MODEL_ID`                 | Gemini model fallback when `STRANDS_MODEL_ID` is empty.                                                                                              |
| `GROQ_API_KEY`                    | Enables ingredient recognition and cooking step checks; also required if Groq is selected as the Strands provider.                                     |
| `GROQ_MODEL_ID`                   | Groq model used for vision and Groq-backed agent calls.                                                                                                |
| `TRANSCRIBE_PROVIDER`             | `aws` selects Amazon Transcribe for video imports (requires S3); `local` selects faster-whisper. Audio imports and audio notes use faster-whisper. |
| `WHISPER_MODEL`                   | faster-whisper model name; default is `base`.                                                                                                        |
| `WHISPER_DEVICE`                  | Inference device; default is `cpu`.                                                                                                                  |
| `WHISPER_COMPUTE_TYPE`            | faster-whisper compute type; default is `int8` on CPU.                                                                                               |
| `WHISPER_LANGUAGE`                | Optional language hint. Empty means automatic detection.                                                                                               |
| `AWS_REGION`                      | AWS region for DynamoDB, S3, and optional Transcribe.                                                                                                  |
| `ANDAAZ_DYNAMODB_TABLE`           | DynamoDB table name. The table must have a string partition key named `pk`. If unset, the app uses SQLite.                                           |
| `ANDAAZ_S3_BUCKET`                | S3 bucket for AWS Transcribe video imports and optional uploaded media storage.                                                                        |
| `ANDAAZ_S3_EXPECTED_BUCKET_OWNER` | Optional AWS account ID check for S3 requests.                                                                                                         |

AWS access uses the standard boto3 credential provider chain. Amazon Transcribe requires S3 access and permission to start/read transcription jobs. DynamoDB storage requires a configured table and suitable IAM permissions; when no table is configured, records go to SQLite and are not automatically copied into DynamoDB. Local media is saved under `backend/data/media`.

## API routes

| Method   | Route                                       | Purpose                                                                |
| -------- | ------------------------------------------- | ---------------------------------------------------------------------- |
| `GET`  | `/api/status`                             | Reports configured storage, agents, scanner, and transcription status. |
| `GET`  | `/api/recipes`                            | Lists saved recipes.                                                   |
| `GET`  | `/api/recipes/{recipe_id}`                | Gets one saved recipe.                                                 |
| `PUT`  | `/api/recipes/{recipe_id}`                | Saves recipe edits.                                                    |
| `POST` | `/api/recipes/{recipe_id}/clarifications` | Adds a creator clarification.                                          |
| `POST` | `/api/recipes/{recipe_id}/scale`          | Recalculates an imported video recipe for a serving count.             |
| `POST` | `/api/recipes/{recipe_id}/timings`        | Generates and saves step timer suggestions when needed.                |
| `POST` | `/api/recipes/import`                     | Queues a video upload and recipe extraction job.                       |
| `POST` | `/api/recipes/import-audio`               | Queues an audio upload and recipe extraction job.                      |
| `GET`  | `/api/jobs/{job_id}`                      | Checks import job progress.                                            |
| `POST` | `/api/ask`                                | Sends a text question about a recipe step to Groq.                     |
| `POST` | `/api/check-step`                         | Checks flame/report plus optional cooking photo or audio note.         |
| `POST` | `/api/ingredients/identify`               | Identifies likely supported ingredients in an image.                   |
| `GET`  | `/api/media/{key}`                        | Serves saved media.                                                    |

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

**Model provider note:** We originally planned to use Amazon Bedrock for the project’s AI models, but Bedrock access was unavailable in our account. We therefore built the Strands agent workflow using Gemini and Groq as the model providers.
