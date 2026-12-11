AI MEETING INTELLIGENCE — CLAUDE + RAG KEY POINTS PATCH

WHAT THIS PATCH DOES
- Keeps Anthropic Claude as the AI provider.
- Loads full-transcript input/output examples from backend/dataset/meeting_key_points_training.jsonl.
- Uses lightweight TF-IDF/cosine retrieval (RAG) to select up to 3 similar dataset examples for each meeting transcript.
- Extracts decisions from only the newest message, preserving the existing decision-tracking workflow.
- Generates concise speaker-wise Key Points from the whole transcript and replaces the previous Key Points only when Claude returns a valid summary.
- Displays Key Points as "Speaker: concise summary" in the frontend.
- Adds RAG dataset count to GET /ai/status.
- Uses only Python standard-library retrieval code; no new Python package is required.

INSTALL
1. Stop the FastAPI backend and make backups of your current files.
2. Copy backend/analysis.py from this patch over your project's backend/analysis.py.
3. Copy backend/main.py from this patch over your project's backend/main.py.
4. Copy backend/dataset/meeting_key_points_training.jsonl into the same folder in your project, replacing the old dataset. This bundle has 15 full-transcript examples.
5. Copy frontend/src/main.jsx from this patch over your project's frontend/src/main.jsx.
6. Check backend/.env has ANTHROPIC_API_KEY=your_real_key and optionally ANTHROPIC_MODEL=claude-sonnet-5. Never share your real API key.
7. Ensure the backend environment has packages from backend/requirements.txt installed. No extra package was added for RAG.
8. Restart backend and frontend.
9. Open http://127.0.0.1:8000/ai/status. Expect configured=true, rag_enabled=true, and dataset_examples=15 when the API key and dataset are present.
10. Open a meeting and send a new message. The system will summarize the entire transcript, refresh Key Points, and continue extracting decisions from the new message.

NOTES
- This is retrieval-augmented generation (RAG), not model fine-tuning. Similar examples are retrieved from the JSONL file and included in the Claude prompt.
- Claude API must be configured and available for newly generated concise summaries. If the API fails, the backend preserves the previous Key Points rather than replacing them with raw messages; decision rule fallback still runs.
- Existing Key Points are refreshed after the next successful Claude summary. To test immediately, send a new message after restarting.
- The current endpoint calls the model on each new contribution, so API usage grows with message count. For a production deployment, consider a manual/debounced summary button or background job.
