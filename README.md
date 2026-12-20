# Andaaz Se

**Preserve the recipe. Pass on the instinct.**

Andaaz Se turns family cooking videos and audio recordings into editable, serving-sized recipes and step-by-step cooking guidance. It combines a React and TypeScript frontend with a FastAPI backend, Strands recipe agents, local speech transcription, and Groq-powered ingredient and cooking checks.

## Features

- Import cooking videos or audio recordings. The backend transcribes them with faster-whisper and saves the media, transcript, and generated recipe in the recipe library.
- Build an editable recipe for a chosen serving count, with estimated ingredient quantities, taste changes, and cooking steps.
- Cook one step at a time with step-specific timer suggestions, voice commands, read aloud, and optional photo or audio progress checks.
- Scan ingredient photos for supported produce, spices, and pantry ingredients. Powder results include a short visual clue, including coffee and tea alternatives when relevant.
- Save recipes as PDF and store recipe data locally or in DynamoDB, with media optionally stored in S3.

## Run locally

Use Node.js 20 or newer and Python 3.10 or newer.

From the project root, install the frontend and backend dependencies.

~~~powershell
cd frontend
npm install
cd ../backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
~~~

Start the API from the backend directory.

~~~powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8002
~~~

In a second terminal, start the workspace from the frontend directory.

~~~powershell
npm run dev
~~~

Open [the cooking studio](http://localhost:4178). The frontend proxies API requests to port 8002. Local recipes and uploaded media are stored in \`backend/data\`. Four editable starter recipes are added on first launch.

## What works

- Browse and edit recipes, record creator clarifications, and scale ingredient estimates for a selected serving count.
- Resume a step-by-step cooking session in the same browser.
- Capture or upload a single ingredient image and see the classifier’s closest matches. The supported labels are shown in the scanner.
- Import a cooking video or audio recording, transcribe it locally with faster-whisper, and create an editable recipe scaled to the requested servings and taste changes. Video imports also sample reference screenshots with OpenCV; audio imports use spoken evidence only.
- Review the transcript, scaled main-ingredient weight, and other quantities in the saved recipe. Cook through dynamically generated one-step cards; use Groq to check a text or audio report and optional cooking photo against the current step.
- DynamoDB and S3 can replace local persistence. Cooking sessions show recipe instructions without checking users' live cooking images.

Starter recipes have no source-video frames. Ingredient scaling is an estimate and should be adjusted to taste. Cooking time does not scale proportionally.

## AWS integration

Copy \`backend/.env.example\` to \`backend/.env\` and set the values for the services you use. The app uses the standard AWS credential provider chain. No credential file is required for local recipe browsing or ingredient classification.

- Strands runs the recipe agents on Gemini using \`GEMINI_API_KEY\` and \`GEMINI_MODEL_ID\`.
- \`GROQ_API_KEY\` enables ingredient photo recognition using Groq vision. Keep both provider keys in \`backend/.env\` and out of source code.
- \`ANDAAZ_S3_BUCKET\` enables S3 storage for uploaded videos and reference frames.
- \`ANDAAZ_S3_EXPECTED_BUCKET_OWNER\` optionally pins S3 requests to the expected AWS account ID.
- \`TRANSCRIBE_LANGUAGE\` selects the transcription language, defaulting to \`en-US\`.
- \`TRANSCRIBE_PROVIDER=local\` uses faster-whisper on the backend CPU. Set it to \`aws\` to use Amazon Transcribe for videos stored in S3.
- \`WHISPER_MODEL\`, \`WHISPER_DEVICE\`, \`WHISPER_COMPUTE_TYPE\`, and \`WHISPER_LANGUAGE\` configure local transcription. The defaults use the \`base\` model on CPU with automatic language detection. The model downloads on first use.
- \`ANDAAZ_DYNAMODB_TABLE\` selects a DynamoDB table with a string partition key named \`pk\`. This workspace is configured for \`andaaz-se-recipes\` in \`ap-southeast-2\`, using on-demand billing. The table has been created for this project. When the setting is omitted, the app uses SQLite.
- DynamoDB access uses the standard AWS credential provider chain and needs permission to read and write items in the configured table. Existing local SQLite records are not copied to DynamoDB automatically.

Agent calls and transcription use AWS services and can incur charges. Video import runs as a background task in the API process. A process restart can interrupt an import, so re-import interrupted jobs.

The agent layer uses [Strands agents as tools](https://strandsagents.com/docs/user-guide/sdk/multi-agent/agents-as-tools/) with Gemini. The ingredient scanner uses the [Groq API](https://console.groq.com/docs/vision).

## Ingredient scanner

Ingredient recognition sends the submitted image to Groq vision and constrains the result to supported fruit, vegetable, spice, and pantry labels. It reports visible form and texture, including powdered ingredients and coffee-versus-tea alternatives when they look similar. If the image is unclear, mixed, or salt, sugar, and clear oil cannot be distinguished reliably, the scanner can return no match. Recognition needs a valid `GROQ_API_KEY` in `backend/.env` and an internet connection. Do not put the key in frontend code or commit it.

## Checks

~~~powershell
cd frontend
npm run build
cd ../backend
.\.venv\Scripts\python.exe -m unittest discover -s tests
~~~
