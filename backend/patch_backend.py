"""Safely patch an existing AI Meeting Intelligence Platform backend.
Run from this folder with: py patch_backend.py
Backs up models.py, analysis.py, and main.py before changing them.
"""
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parent
FILES = {name: ROOT / name for name in ("models.py", "analysis.py", "main.py")}
missing = [name for name, path in FILES.items() if not path.exists()]
if missing:
    print("ERROR: Copy patch_backend.py into your backend folder. Missing: " + ", ".join(missing))
    sys.exit(1)

original = {name: path.read_text(encoding="utf-8") for name, path in FILES.items()}
updated = dict(original)

# 1) Add persistent KeyPoint storage. SQLAlchemy create_all at app startup creates the new table.
models = updated["models.py"]
if 'class KeyPoint(Base):' not in models:
    rel_line = '    decisions = relationship("Decision", back_populates="meeting", cascade="all, delete-orphan")'
    if rel_line not in models:
        raise RuntimeError('Could not find the Meeting.decisions relationship in models.py; no files were changed.')
    models = models.replace(rel_line, rel_line + '\n    key_points = relationship("KeyPoint", back_populates="meeting", cascade="all, delete-orphan")', 1)
    models += '''\n\nclass KeyPoint(Base):
    __tablename__ = "key_points"
    id = Column(Integer, primary_key=True, index=True)
    meeting_id = Column(Integer, ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False, index=True)
    speaker = Column(String(120), nullable=False)
    point_text = Column(Text, nullable=False)
    evidence_quote = Column(Text, nullable=True)
    timestamp = Column(String(20), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    meeting = relationship("Meeting", back_populates="key_points")
'''
updated["models.py"] = models

# 2) Add message-level AI extraction (LLM when configured, sensible rule-based fallback otherwise).
analysis = updated["analysis.py"]
helper_path = ROOT / "analysis_message_helper.py"
if 'def analyze_message_insights(' not in analysis:
    if not helper_path.exists():
        raise RuntimeError("analysis_message_helper.py is missing; no files were changed.")
    analysis += "\n\n" + helper_path.read_text(encoding="utf-8")
updated["analysis.py"] = analysis

# 3) Update main.py while preserving unrelated routes and settings.
main = updated["main.py"]
if 'analyze_message_insights' not in main:
    if 'from analysis import analyze_transcript' not in main:
        raise RuntimeError('Could not find the analysis import in main.py; no files were changed.')
    main = main.replace('from analysis import analyze_transcript', 'from analysis import analyze_transcript, analyze_message_insights', 1)

# Replace get_meeting route to include key_points in the API response.
get_route = re.compile(r'@app\.get\("/meetings/\{meeting_id\}"\)\s*def get_meeting\(.*?(?=\n@app\.)', re.S)
get_match = get_route.search(main)
if not get_match:
    raise RuntimeError('Could not find GET /meetings/{meeting_id} in main.py; no files were changed.')
get_code = '''@app.get("/meetings/{meeting_id}")
def get_meeting(meeting_id: int, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting = require_meeting(db, meeting_id)
    membership = require_approved(db, meeting_id, user)
    members = db.query(models.MeetingMembership).options(joinedload(models.MeetingMembership.user)).filter_by(meeting_id=meeting_id, status="approved").all()
    pending = []
    if membership.role == "head":
        pending = db.query(models.MeetingMembership).options(joinedload(models.MeetingMembership.user)).filter_by(meeting_id=meeting_id, status="pending").all()
    decisions = db.query(models.Decision).filter_by(meeting_id=meeting_id).order_by(models.Decision.created_at.asc(), models.Decision.id.asc()).all()
    key_points = db.query(models.KeyPoint).filter_by(meeting_id=meeting_id).order_by(models.KeyPoint.created_at.asc(), models.KeyPoint.id.asc()).all()
    return {"id": meeting.id, "title": meeting.title, "meeting_code": meeting.meeting_code, "transcript": meeting.transcript, "created_at": meeting.created_at, "role": membership.role, "members": [{"user_id": m.user_id, "name": m.user.name, "email": m.user.email, "role": m.role} for m in members], "pending_requests": [{"user_id": m.user_id, "name": m.user.name, "email": m.user.email, "requested_at": m.requested_at} for m in pending], "decisions": decisions, "key_points": key_points}
'''
main = main[:get_match.start()] + get_code + main[get_match.end():]

# Replace contribution endpoint: append-only transcript + automatic AI extraction for each message.
contrib_route = re.compile(r'@app\.post\("/meetings/\{meeting_id\}/contributions"\)\s*def add_contribution\(.*?(?=\n@app\.)', re.S)
contrib_match = contrib_route.search(main)
if not contrib_match:
    raise RuntimeError('Could not find POST /meetings/{meeting_id}/contributions in main.py; no files were changed.')
contrib_code = '''@app.post("/meetings/{meeting_id}/contributions")
def add_contribution(meeting_id: int, payload: schemas.ContributionIn, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_approved(db, meeting_id, user)
    meeting = require_meeting(db, meeting_id)
    stamp = datetime.utcnow().strftime("%H:%M:%S")
    clean = " ".join(payload.text.split()).strip()
    if not clean:
        raise HTTPException(status_code=422, detail="Message cannot be empty.")

    # Append-only transcript: all approved users (including the head) can contribute.
    line = f"[{stamp}] {user.name}: {clean}"
    meeting.transcript = (meeting.transcript.rstrip() + "\\n" if meeting.transcript.strip() else "") + line

    existing_topics = [row[0] for row in db.query(models.Decision.topic).filter(models.Decision.meeting_id == meeting_id).distinct().all()]
    insights = analyze_message_insights(line, existing_topics)
    existing_signatures = {(d.topic, d.decision_text, d.evidence_quote) for d in db.query(models.Decision).filter_by(meeting_id=meeting_id).all()}
    created_decisions = []
    for item in insights.get("decisions", []):
        topic = item.get("topic") or "General Decision"
        decision_text = item.get("decision_text") or "Decision needs review"
        signature = (topic, decision_text, item.get("evidence_quote"))
        if signature in existing_signatures:
            continue
        decision = models.Decision(
            meeting_id=meeting.id, topic=topic, decision_text=decision_text,
            reason=item.get("reason"), issue=item.get("issue"), owner=item.get("owner") or user.name,
            evidence_quote=item.get("evidence_quote") or clean,
            evidence_speaker=item.get("evidence_speaker") or user.name,
            evidence_timestamp=item.get("evidence_timestamp") or stamp, status="Active",
        )
        db.add(decision)
        created_decisions.append(decision)
        existing_signatures.add(signature)

    created_key_points = 0
    for item in insights.get("key_points", []):
        point_text = " ".join(str(item.get("point_text") or "").split()).strip()
        evidence_quote = str(item.get("evidence_quote") or clean).strip()
        if not point_text:
            continue
        duplicate = db.query(models.KeyPoint).filter_by(meeting_id=meeting_id, point_text=point_text, evidence_quote=evidence_quote).first()
        if duplicate:
            continue
        db.add(models.KeyPoint(meeting_id=meeting.id, speaker=user.name, point_text=point_text, evidence_quote=evidence_quote, timestamp=stamp))
        created_key_points += 1

    db.commit()
    for topic in {decision.topic for decision in created_decisions}:
        relink_topic_statuses(db, meeting_id, topic)
    return {"status": "added", "speaker": user.name, "timestamp": stamp, "decisions_created": len(created_decisions), "key_points_created": created_key_points}
'''
main = main[:contrib_match.start()] + contrib_code + main[contrib_match.end():]

# Disallow transcript replacement even for the head. Keep title update functionality for authorized head.
update_route = re.compile(r'@app\.put\("/meetings/\{meeting_id\}"\)\s*def update_meeting\(.*?(?=\n@app\.)', re.S)
update_match = update_route.search(main)
if not update_match:
    raise RuntimeError('Could not find PUT /meetings/{meeting_id} in main.py; no files were changed.')
update_code = '''@app.put("/meetings/{meeting_id}")
def update_meeting(meeting_id: int, payload: schemas.MeetingUpdate, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_head(db, meeting_id, user)
    meeting = require_meeting(db, meeting_id)
    if payload.transcript is not None:
        raise HTTPException(status_code=403, detail="Meeting transcript is append-only. Send a message instead of editing it.")
    if payload.title is not None:
        meeting.title = payload.title.strip()
    db.commit()
    db.refresh(meeting)
    return {"id": meeting.id, "title": meeting.title, "transcript": meeting.transcript}
'''
main = main[:update_match.start()] + update_code + main[update_match.end():]
updated["main.py"] = main

# Write backups and files only after all anchors validated.
for name, path in FILES.items():
    backup = path.with_suffix(path.suffix + ".before_auto_insights.bak")
    shutil.copy2(path, backup)
for name, path in FILES.items():
    path.write_text(updated[name], encoding="utf-8")
print("Patch applied successfully.")
print("Created backups: models.py.before_auto_insights.bak, analysis.py.before_auto_insights.bak, main.py.before_auto_insights.bak")
print("Restart Uvicorn so the new key_points table is created and the routes reload.")
