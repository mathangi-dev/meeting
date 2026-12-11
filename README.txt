AI MEETING INTELLIGENCE PLATFORM — APPEND-ONLY CONVERSATION + AUTOMATIC AI INSIGHTS

This update changes the meeting workflow to match the requested behavior:

1. Every approved participant, including the meeting head, can send a message.
2. The meeting transcript is append-only. No user, including the head, can edit or replace existing transcript text.
3. The transcript shows each message under the sender's account name and timestamp, for example:
   Hary
   14:22:08
   We will use PostgreSQL.
4. When a participant sends a message, the backend immediately analyzes that message.
5. Detected decisions appear under the Decisions Taken section/tab.
6. Important points (tasks, deadlines, concerns, plans, requirements, risks, updates) appear under the new Key Points section/tab.
7. Only the meeting head can edit or remove extracted decisions. No one can edit the transcript.

FRONTEND INSTALL
1. Stop the frontend server (Ctrl+C).
2. Copy update_package/frontend/src/main.jsx to your existing frontend/src/main.jsx.
3. Copy update_package/frontend/src/style.css to your existing frontend/src/style.css.
4. Restart the frontend from the frontend folder:
   npm run dev -- --host 0.0.0.0
5. Refresh the site with Ctrl+Shift+R.

BACKEND INSTALL
1. Copy all three files from update_package/backend/ into your existing backend/ folder, beside main.py, models.py, and analysis.py:
   - patch_backend.py
   - analysis_message_helper.py
2. Open a terminal in your backend folder and run:
   py patch_backend.py
3. The script creates backup files before changing anything:
   models.py.before_auto_insights.bak
   analysis.py.before_auto_insights.bak
   main.py.before_auto_insights.bak
4. Restart the backend. For example:
   py -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
5. The backend creates the new key_points table automatically when it starts.

AI BEHAVIOR
- If ANTHROPIC_API_KEY is configured in backend/.env, each new message is analyzed with the configured model for decisions and key points.
- If no API key is configured or the model call fails, the existing rule-based fallback detects common decision phrases and important-point keywords. The fallback is less capable than the configured AI model.

IMPORTANT
- Do not replace your whole backend/main.py manually. The patch script updates only the required parts and preserves unrelated routes/settings.
- Transcript edits sent directly to PUT /meetings/{meeting_id} are rejected, even for the meeting head. Messages must be added using POST /meetings/{meeting_id}/contributions.
- The new Key Points records are stored in a separate key_points database table; existing meeting, membership, and decision records are preserved.
