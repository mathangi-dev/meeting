# Threadline — AI Meeting Intelligence Platform (updated prototype)

A React + FastAPI prototype for meeting spaces with **one head per meeting**, individual accounts, join-request approval, head-only editing, and decision/evidence history.

## Features in this build
- Register and sign in with an individual account (passwords are scrypt-hashed).
- Every new meeting gets its creator as its head.
- Members request access; the head approves or rejects each request.
- Only approved members can read a meeting's transcript, members, decisions, and evidence.
- The meeting head alone can edit the transcript and decision records, and run AI analysis.
- React dashboard, animated responsive UI, private meeting-code lookup, join-request queue, evidence modal, and decision editor.
- Meetings are not listed publicly; users must know the unique code to request access.
- The dashboard automatically polls for join requests and approvals every four seconds; no manual reload is required.
- Approved participants can use Chrome microphone speech recognition from their own device; recognized text is labeled with their signed-in account name. This prototype sends recognized text, not raw audio, to the server.
- SQLite database, so no separate database server is needed.
- AI analysis is triggered by the meeting head with **Analyze with AI**. If `ANTHROPIC_API_KEY` is configured, it calls the Anthropic LLM; otherwise it uses the built-in rule-based fallback. The fallback is not a full LLM and may miss decisions.

## Requirements
- Python 3.12 or 3.13 is recommended for broad AI-library compatibility (the base prototype can also run on newer Python versions if dependencies support them).
- Node.js 20+ and npm for the React frontend.

## Run it on Windows / VS Code

### 1. Backend
Open a VS Code terminal and run:

```powershell
cd backend
py -m venv venv
.\venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
uvicorn main:app --reload
```

Keep this terminal open. API docs: http://127.0.0.1:8000/docs

If PowerShell blocks activation, use Command Prompt instead:

```bat
venv\Scripts\activate.bat
```

### 2. React frontend
Open a second terminal from the project root (the folder containing `backend` and `frontend`):

```powershell
cd frontend
npm install
npm run dev
```

Open the Vite URL printed in the terminal:
- Primary / Mobile / Desktop: `https://ancient-fox.lancert.dev:5173/`

> **Note on Mobile Microphone & HTTPS**:
> Modern mobile browsers (Chrome on Android, Safari on iOS) strictly require a **Secure Context (HTTPS)** to allow microphone recording over LAN IPs.
> The Vite development server uses the trusted Lancert certificate (`ancient-fox.lancert.dev`) and an automatic backend reverse proxy (`/auth`, `/meetings`, `/dashboard`, `/ai`, `/decisions`) to completely prevent mixed-content security blocks.
> Because `ancient-fox.lancert.dev` is signed by a public Certificate Authority (Let's Encrypt), mobile and desktop browsers trust it automatically without requiring manual root CA certificate imports.

### 3. Optional: enable LLM-based analysis

Copy `backend/.env.example` to `backend/.env` and set your Anthropic API key:

```env
ANTHROPIC_API_KEY=your_api_key_here
ANTHROPIC_MODEL=claude-sonnet-5
```

Restart the backend after changing `.env`. Keep this key private and never put it in the React frontend. Without a key, the prototype still runs using its rule-based fallback. Check `http://127.0.0.1:8000/ai/status` to see which mode is active.

### 4. First use
1. Register an account.
2. Create a meeting; your account becomes that meeting's head and a unique code is generated. Share the code privately.
3. A teammate registers their own account in their own browser/device and opens **Find a meeting**.
4. They request access. The head opens the meeting workspace and approves or rejects them.
5. Approved members can view the transcript and decision evidence. Only the head can edit and analyze.

To test approval with one computer, register two accounts in two different browsers (or a normal window and an incognito window). Use the first account to create a meeting and the second to request access.

## Transcript format
The prototype accepts pasted transcript text. Use one speaker per line, optionally with a timestamp:

```text
[02:10] Hary: For the database, we'll use MySQL.
[14:05] Neelakandan: I see a performance issue with MySQL.
[18:42] Hary: Let's move to PostgreSQL because of the performance issue.
```

The speaker name in a transcript is currently a transcript label. **Live microphone capture and automatic linking of a device's audio stream to its logged-in account are not implemented yet.** That is a next-stage feature; a mixed audio recording cannot reliably be attributed to a logged-in user without a per-participant audio stream or diarization.

## Data and security notes
- SQLite file: `backend/meeting_intelligence.db`.
- Existing prototype databases are migrated to add the decision `updated_at` field. Legacy seeded meetings without a head account are hidden from the new workspace list; create a new meeting under a registered account.
- This is a local prototype, not production-ready authentication. Before public deployment, add HTTPS, rate limiting, stronger session controls, backups, and a proper privacy policy.
- Do not commit credentials or API keys.

## Current scope / next steps
This build covers accounts, meeting ownership, approvals, view-only member access, transcript and decision editing by the head, and evidence display. Planned next: per-participant live audio, speaker attribution from each device, persistent meeting-session timelines inside a project, notification delivery, and a richer temporal knowledge graph.


## Join request integer parsing fix

The join-request UI now sends the alphanumeric private meeting code to `POST /meetings/join-request`. The backend looks up the meeting by code and uses its numeric database ID internally, so the code is never parsed as an integer path parameter. Replace the old project folder with this extracted version and restart both backend and frontend.
