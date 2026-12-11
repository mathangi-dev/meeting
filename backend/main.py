from datetime import datetime, timedelta
import hashlib, secrets, re, io, wave
from typing import Optional, List

from fastapi import FastAPI, Depends, HTTPException, Header, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func, inspect, text
import speech_recognition as sr

import models, schemas
from database import engine, get_db
from analysis import (
    analyze_transcript,
    analyze_message_insights,
    summarize_full_transcript_key_points,
    analyze_contextual_meeting_intelligence,
    KEY_POINT_EXAMPLES,
    normalize_transcript,
    is_claude_credits_exhausted,
    reset_claude_credits_state,
    ANTHROPIC_API_KEY,
)

models.Base.metadata.create_all(bind=engine)

# Database schema migration for existing databases
with engine.begin() as conn:
    meeting_columns = {c["name"] for c in inspect(engine).get_columns("meetings")}
    if "meeting_code" not in meeting_columns:
        conn.execute(text("ALTER TABLE meetings ADD COLUMN meeting_code VARCHAR(20)"))
    if "project_id" not in meeting_columns:
        conn.execute(text("ALTER TABLE meetings ADD COLUMN project_id INTEGER"))
    if "status" not in meeting_columns:
        conn.execute(text("ALTER TABLE meetings ADD COLUMN status VARCHAR(20) DEFAULT 'active'"))
    if "closed_at" not in meeting_columns:
        conn.execute(text("ALTER TABLE meetings ADD COLUMN closed_at DATETIME"))
    if "closed_by_id" not in meeting_columns:
        conn.execute(text("ALTER TABLE meetings ADD COLUMN closed_by_id INTEGER"))

    decision_columns = {c["name"] for c in inspect(engine).get_columns("decisions")}
    if "updated_at" not in decision_columns:
        conn.execute(text("ALTER TABLE decisions ADD COLUMN updated_at DATETIME"))
        conn.execute(text("UPDATE decisions SET updated_at = created_at WHERE updated_at IS NULL"))
    if "is_published" not in decision_columns:
        conn.execute(text("ALTER TABLE decisions ADD COLUMN is_published BOOLEAN DEFAULT 1"))
        conn.execute(text("UPDATE decisions SET is_published = 0 WHERE reason IS NULL OR reason NOT LIKE 'Published from Key Points%'"))
    if "project_id" not in decision_columns:
        conn.execute(text("ALTER TABLE decisions ADD COLUMN project_id INTEGER"))
    if "original_meeting_id" not in decision_columns:
        conn.execute(text("ALTER TABLE decisions ADD COLUMN original_meeting_id INTEGER"))
    if "created_by_id" not in decision_columns:
        conn.execute(text("ALTER TABLE decisions ADD COLUMN created_by_id INTEGER"))
    if "updated_by_id" not in decision_columns:
        conn.execute(text("ALTER TABLE decisions ADD COLUMN updated_by_id INTEGER"))
    if "previous_version_id" not in decision_columns:
        conn.execute(text("ALTER TABLE decisions ADD COLUMN previous_version_id INTEGER"))
    if "version" not in decision_columns:
        conn.execute(text("ALTER TABLE decisions ADD COLUMN version INTEGER DEFAULT 1"))

    # Backfill Project entities for meetings without a project_id
    legacy_meetings = conn.execute(text("SELECT id, title, meeting_code, created_at FROM meetings WHERE project_id IS NULL")).fetchall()
    for m_row in legacy_meetings:
        mid, mtitle, mcode, mcreated = m_row[0], m_row[1], m_row[2], m_row[3]
        if not mcode:
            mcode = "MTG-" + secrets.token_hex(5).upper()
            conn.execute(text("UPDATE meetings SET meeting_code = :code WHERE id = :id"), {"code": mcode, "id": mid})

        head_res = conn.execute(text("SELECT user_id FROM meeting_memberships WHERE meeting_id = :mid AND role = 'head' LIMIT 1"), {"mid": mid}).fetchone()
        head_id = head_res[0] if head_res else 1

        existing_proj = conn.execute(text("SELECT id FROM projects WHERE project_code = :code"), {"code": mcode}).fetchone()
        if existing_proj:
            pid = existing_proj[0]
        else:
            res = conn.execute(
                text("INSERT INTO projects (title, project_code, created_at, created_by_id) VALUES (:title, :code, :created_at, :head_id)"),
                {"title": mtitle or "Project Workspace", "code": mcode, "created_at": mcreated or datetime.utcnow(), "head_id": head_id}
            )
            pid = res.lastrowid

        conn.execute(text("UPDATE meetings SET project_id = :pid, status = COALESCE(status, 'active') WHERE id = :mid"), {"pid": pid, "mid": mid})

        # Backfill project memberships from meeting memberships
        m_members = conn.execute(text("SELECT user_id, role, status, requested_at, decided_at FROM meeting_memberships WHERE meeting_id = :mid"), {"mid": mid}).fetchall()
        for mem in m_members:
            uid, role, status, req_at, dec_at = mem[0], mem[1], mem[2], mem[3], mem[4]
            exists_pm = conn.execute(text("SELECT id FROM project_memberships WHERE project_id = :pid AND user_id = :uid"), {"pid": pid, "uid": uid}).fetchone()
            if not exists_pm:
                conn.execute(
                    text("INSERT INTO project_memberships (project_id, user_id, role, status, requested_at, decided_at) VALUES (:pid, :uid, :role, :status, :req_at, :dec_at)"),
                    {"pid": pid, "uid": uid, "role": role, "status": status, "req_at": req_at or datetime.utcnow(), "dec_at": dec_at}
                )

        # Backfill decisions with project_id and original_meeting_id
        conn.execute(
            text("UPDATE decisions SET project_id = :pid, original_meeting_id = :mid, created_by_id = COALESCE(created_by_id, :head_id), version = COALESCE(version, 1) WHERE meeting_id = :mid AND project_id IS NULL"),
            {"pid": pid, "mid": mid, "head_id": head_id}
        )

app = FastAPI(title="AI Meeting Intelligence Platform", version="0.6.0", description="Team-owned meetings, join approvals, decision history, and evidence.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

def password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return salt.hex() + "$" + digest.hex()

def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split("$", 1)
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
        return secrets.compare_digest(actual.hex(), digest_hex)
    except Exception:
        return False

def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def get_current_user(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Please log in to continue.")
    token = authorization.split(" ", 1)[1].strip()
    row = db.query(models.SessionToken).filter(models.SessionToken.token_hash == token_digest(token)).first()
    if not row or row.expires_at < datetime.utcnow():
        raise HTTPException(status_code=401, detail="Your session expired. Please log in again.")
    user = db.query(models.User).filter(models.User.id == row.user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="User account not found.")
    return user

def membership_for(db: Session, meeting_id: int, user_id: int):
    return db.query(models.MeetingMembership).filter_by(meeting_id=meeting_id, user_id=user_id).first()

def require_project(db: Session, project_id: int):
    project = db.query(models.Project).filter(models.Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    return project

def require_project_membership(db: Session, project_id: int, user: models.User, required_role: Optional[str] = None):
    membership = db.query(models.ProjectMembership).filter_by(project_id=project_id, user_id=user.id).first()
    if not membership:
        raise HTTPException(status_code=403, detail="Access denied. You are not a member of this project.")
    if membership.status == "revoked":
        raise HTTPException(status_code=403, detail="Your access to this project has been revoked by the project host.")
    if membership.status != "approved":
        raise HTTPException(status_code=403, detail="You must be approved for this project first.")
    if required_role == "head" and membership.role != "head":
        raise HTTPException(status_code=403, detail="Only the project head can perform this action.")
    return membership

def require_meeting(db: Session, meeting_id: int):
    meeting = db.query(models.Meeting).filter(models.Meeting.id == meeting_id).first()
    if not meeting:
        raise HTTPException(status_code=404, detail="Meeting not found.")
    return meeting

def require_meeting_access(db: Session, meeting_id: int, user: models.User, required_role: Optional[str] = None, require_active: bool = False):
    meeting = require_meeting(db, meeting_id)
    if require_active and meeting.status == "closed":
        raise HTTPException(status_code=403, detail="This meeting is closed and read-only. No modifications are permitted.")
    if meeting.project_id:
        membership = require_project_membership(db, meeting.project_id, user, required_role=required_role)
        return meeting, membership
    else:
        membership = membership_for(db, meeting.id, user.id)
        if not membership:
            raise HTTPException(status_code=403, detail="You must be approved for this meeting first.")
        if membership.status == "revoked":
            raise HTTPException(status_code=403, detail="Your access has been revoked by the meeting host.")
        if membership.status != "approved":
            raise HTTPException(status_code=403, detail="You must be approved for this meeting first.")
        if required_role == "head" and membership.role != "head":
            raise HTTPException(status_code=403, detail="Only the meeting head can perform this action.")
        return meeting, membership

def relink_topic_statuses(db: Session, project_id: int, topic: str):
    """Keep one current decision per topic inside a project workspace."""
    rows = (db.query(models.Decision)
            .filter(models.Decision.project_id == project_id, models.Decision.topic == topic)
            .order_by(models.Decision.created_at.asc(), models.Decision.id.asc()).all())
    for row in rows[:-1]:
        if row.status == "Active":
            row.status = "Superseded"
    if rows and rows[-1].status != "Completed":
        rows[-1].status = "Active"
    db.commit()

def get_project_memory(db: Session, project_id: Optional[int], current_meeting_id: Optional[int] = None) -> dict:
    """Retrieve historical project context (past decisions, pending action items, unresolved conflicts) to seed cross-meeting AI memory."""
    if not project_id:
        return {"past_decisions": [], "pending_action_items": [], "unresolved_discussions": []}

    decisions = db.query(models.Decision).filter_by(project_id=project_id, is_published=True).all()
    past_decisions = []
    for d in decisions:
        orig_s_num = d.original_meeting.session_number if d.original_meeting else 1
        past_decisions.append({
            "id": d.id,
            "topic": d.topic,
            "decision_text": d.decision_text,
            "status": d.status,
            "version": d.version or 1,
            "meeting_id": d.meeting_id,
            "original_meeting_id": d.original_meeting_id,
            "original_meeting_session_number": orig_s_num,
        })

    pending_tasks = db.query(models.ActionItem).filter_by(project_id=project_id, status="Pending").all()
    pending_action_items = [{
        "id": a.id,
        "task_description": a.task_description,
        "owner": a.owner,
        "deadline": a.deadline,
        "status": a.status,
        "topic": a.topic,
    } for a in pending_tasks]

    unresolved = db.query(models.UnresolvedDiscussion).filter_by(project_id=project_id, status="Unresolved").all()
    unresolved_list = [{
        "id": u.id,
        "topic": u.topic,
        "conflict_type": u.conflict_type,
        "summary": u.summary,
        "status": u.status,
    } for u in unresolved]

    return {
        "project_id": project_id,
        "past_decisions": past_decisions,
        "pending_action_items": pending_action_items,
        "unresolved_discussions": unresolved_list,
    }

def meeting_card(db: Session, meeting: models.Meeting, user: models.User, include_code: bool = False):
    project = db.query(models.Project).filter_by(id=meeting.project_id).first() if meeting.project_id else None
    pm = db.query(models.ProjectMembership).filter_by(project_id=meeting.project_id, user_id=user.id).first() if meeting.project_id else None
    mm = membership_for(db, meeting.id, user.id)
    membership = pm or mm

    head_pm = db.query(models.ProjectMembership).filter_by(project_id=meeting.project_id, role="head", status="approved").first() if meeting.project_id else None
    head_mm = db.query(models.MeetingMembership).filter_by(meeting_id=meeting.id, role="head", status="approved").first()
    head_user_id = head_pm.user_id if head_pm else (head_mm.user_id if head_mm else (project.created_by_id if project else None))
    head = db.query(models.User).filter_by(id=head_user_id).first() if head_user_id else None

    count = (db.query(models.Decision).filter_by(project_id=meeting.project_id, is_published=True).count()
             if meeting.project_id else
             db.query(models.Decision).filter_by(meeting_id=meeting.id, is_published=True).count())

    closed_by = db.query(models.User).filter_by(id=meeting.closed_by_id).first() if meeting.closed_by_id else None
    session_count = db.query(models.Meeting).filter_by(project_id=meeting.project_id).count() if meeting.project_id else 1

    card = {
        "id": meeting.id,
        "title": project.title if project else meeting.title,
        "session_title": meeting.title,
        "session_number": meeting.session_number or 1,
        "session_count": session_count,
        "created_at": meeting.created_at,
        "status": meeting.status or "active",
        "closed_at": meeting.closed_at,
        "closed_by_name": closed_by.name if closed_by else None,
        "project_id": meeting.project_id,
        "project_title": project.title if project else meeting.title,
        "head_name": head.name if head else "Former meeting",
        "member_status": membership.status if membership else "not_requested",
        "member_role": membership.role if membership else None,
        "decision_count": count,
    }
    if include_code:
        card["meeting_code"] = project.project_code if project else meeting.meeting_code
    return card

@app.get("/")
def root():
    return {"app": "AI Meeting Intelligence Platform", "status": "running", "docs": "/docs"}

@app.get("/ai/status")
def ai_status():
    from analysis import ANTHROPIC_API_KEY, MODEL
    exhausted = is_claude_credits_exhausted()
    if not ANTHROPIC_API_KEY or exhausted:
        current_engine = "local_fallback"
    else:
        current_engine = "anthropic_llm"
    return {
        "engine": current_engine,
        "model": MODEL if ANTHROPIC_API_KEY else None,
        "configured": bool(ANTHROPIC_API_KEY),
        "credits_exhausted": exhausted,
        "rag_enabled": bool(KEY_POINT_EXAMPLES),
        "dataset_examples": len(KEY_POINT_EXAMPLES),
    }

@app.post("/ai/reset-credits")
def reset_credits():
    reset_claude_credits_state()
    return {"status": "reset", "credits_exhausted": False, "message": "Anthropic circuit breaker reset."}

@app.post("/auth/register", response_model=schemas.AuthOut)
def register(payload: schemas.RegisterIn, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", email):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if db.query(models.User).filter(func.lower(models.User.email) == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    user = models.User(name=payload.name.strip(), email=email, password_hash=password_hash(payload.password))
    db.add(user); db.commit(); db.refresh(user)
    token = secrets.token_urlsafe(40)
    db.add(models.SessionToken(token_hash=token_digest(token), user_id=user.id, expires_at=datetime.utcnow()+timedelta(days=7)))
    db.commit()
    return {"access_token": token, "user": user}

@app.post("/auth/login", response_model=schemas.AuthOut)
def login(payload: schemas.LoginIn, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.query(models.User).filter(func.lower(models.User.email) == email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    token = secrets.token_urlsafe(40)
    db.add(models.SessionToken(token_hash=token_digest(token), user_id=user.id, expires_at=datetime.utcnow()+timedelta(days=7))); db.commit()
    return {"access_token": token, "user": user}

@app.get("/auth/me", response_model=schemas.UserOut)
def me(user: models.User = Depends(get_current_user)):
    return user

@app.post("/auth/logout")
def logout(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        db.query(models.SessionToken).filter_by(token_hash=token_digest(token)).delete(); db.commit()
    return {"status": "logged_out"}

@app.get("/meetings")
def list_meetings(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    # List meetings where user has approved project membership
    approved_pms = db.query(models.ProjectMembership).filter_by(user_id=user.id, status="approved").all()
    approved_proj_ids = [pm.project_id for pm in approved_pms]
    approved_mms = db.query(models.MeetingMembership).filter_by(user_id=user.id, status="approved").all()
    approved_m_ids = [mm.meeting_id for mm in approved_mms]

    cards = []
    # For projects, return ONE continuous project workspace per project
    projects = db.query(models.Project).filter(models.Project.id.in_(approved_proj_ids)).order_by(models.Project.created_at.desc()).all()
    for proj in projects:
        active_m = db.query(models.Meeting).filter_by(project_id=proj.id, status="active").order_by(models.Meeting.session_number.desc(), models.Meeting.created_at.desc()).first()
        latest_m = active_m or db.query(models.Meeting).filter_by(project_id=proj.id).order_by(models.Meeting.session_number.desc(), models.Meeting.created_at.desc()).first()
        if latest_m:
            cards.append(meeting_card(db, latest_m, user, include_code=True))

    # For standalone meetings without project_id (legacy)
    legacy_meetings = db.query(models.Meeting).filter(
        models.Meeting.project_id == None,
        models.Meeting.id.in_(approved_m_ids)
    ).order_by(models.Meeting.created_at.desc()).all()
    for lm in legacy_meetings:
        cards.append(meeting_card(db, lm, user, include_code=True))

    return cards

@app.post("/meetings/find")
def find_meeting(payload: dict, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    code = str(payload.get("code", "")).strip().upper()
    if not code or len(code) > 24:
        raise HTTPException(status_code=422, detail="Enter a valid meeting code.")

    project = db.query(models.Project).filter(func.upper(models.Project.project_code) == code).first()
    if project:
        meeting = db.query(models.Meeting).filter_by(project_id=project.id, status="active").first()
        if not meeting:
            meeting = db.query(models.Meeting).filter_by(project_id=project.id).order_by(models.Meeting.created_at.desc()).first()
        if not meeting:
            meeting = models.Meeting(title=project.title, project_id=project.id, meeting_code=project.project_code, status="active")
            db.add(meeting); db.commit(); db.refresh(meeting)
        return meeting_card(db, meeting, user, include_code=True)

    meeting = db.query(models.Meeting).filter(func.upper(models.Meeting.meeting_code) == code).first()
    if not meeting:
        raise HTTPException(status_code=404, detail="No meeting matches that code. Check it and try again.")
    return meeting_card(db, meeting, user, include_code=True)

@app.post("/meetings")
def create_meeting(payload: schemas.MeetingCreate, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.project_id:
        require_project_membership(db, payload.project_id, user, required_role="head")
        project = require_project(db, payload.project_id)

        # Close any previous active meetings in this project and clear temporary meeting content
        active_meetings = db.query(models.Meeting).filter_by(project_id=project.id, status="active").all()
        for am in active_meetings:
            am.status = "closed"
            am.closed_at = datetime.utcnow()
            am.closed_by_id = user.id
            am.transcript = ""
            db.query(models.KeyPoint).filter_by(meeting_id=am.id).delete(synchronize_session=False)

        existing_sessions = db.query(models.Meeting).filter_by(project_id=project.id).all()
        max_session = max((s.session_number or 0) for s in existing_sessions) if existing_sessions else 0
        next_session_number = max_session + 1

        code = "MTG-" + secrets.token_hex(5).upper()
        while db.query(models.Meeting).filter_by(meeting_code=code).first():
            code = "MTG-" + secrets.token_hex(5).upper()
        meeting = models.Meeting(
            title=payload.title.strip(),
            project_id=project.id,
            session_number=next_session_number,
            meeting_code=code,
            status="active",
            transcript="",
            created_at=datetime.utcnow(),
        )
        db.add(meeting); db.commit(); db.refresh(meeting)
        return meeting_card(db, meeting, user, include_code=True)

    code = "MTG-" + secrets.token_hex(5).upper()
    while db.query(models.Project).filter_by(project_code=code).first() or db.query(models.Meeting).filter_by(meeting_code=code).first():
        code = "MTG-" + secrets.token_hex(5).upper()

    project = models.Project(
        title=payload.title.strip(),
        project_code=code,
        created_by_id=user.id,
        created_at=datetime.utcnow(),
    )
    db.add(project); db.commit(); db.refresh(project)
    db.add(models.ProjectMembership(project_id=project.id, user_id=user.id, role="head", status="approved", decided_at=datetime.utcnow()))

    meeting = models.Meeting(
        title=payload.title.strip(),
        project_id=project.id,
        session_number=1,
        meeting_code=code,
        status="active",
        transcript=payload.transcript.strip(),
        created_at=datetime.utcnow(),
    )
    db.add(meeting); db.commit(); db.refresh(meeting)
    return meeting_card(db, meeting, user, include_code=True)

@app.post("/projects/{project_id}/meetings")
def create_project_meeting(project_id: int, payload: schemas.MeetingCreate, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_project_membership(db, project_id, user, required_role="head")
    project = require_project(db, project_id)

    # Automatically close any existing active meetings in this project and clear temporary content
    active_meetings = db.query(models.Meeting).filter_by(project_id=project_id, status="active").all()
    for am in active_meetings:
        am.status = "closed"
        am.closed_at = datetime.utcnow()
        am.closed_by_id = user.id
        am.transcript = ""
        db.query(models.KeyPoint).filter_by(meeting_id=am.id).delete(synchronize_session=False)

    existing_sessions = db.query(models.Meeting).filter_by(project_id=project_id).all()
    max_session = max((s.session_number or 0) for s in existing_sessions) if existing_sessions else 0
    next_session_number = max_session + 1

    code = "MTG-" + secrets.token_hex(5).upper()
    while db.query(models.Meeting).filter_by(meeting_code=code).first():
        code = "MTG-" + secrets.token_hex(5).upper()

    new_meeting = models.Meeting(
        title=payload.title.strip(),
        project_id=project.id,
        session_number=next_session_number,
        meeting_code=code,
        status="active",
        transcript="",
        created_at=datetime.utcnow(),
    )
    db.add(new_meeting); db.commit(); db.refresh(new_meeting)
    return meeting_card(db, new_meeting, user, include_code=True)

@app.get("/meetings/{meeting_id}")
def get_meeting(meeting_id: int, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting, membership = require_meeting_access(db, meeting_id, user)
    project = db.query(models.Project).filter_by(id=meeting.project_id).first() if meeting.project_id else None

    project_members = []
    pending_requests = []

    if meeting.project_id:
        pms = db.query(models.ProjectMembership).options(joinedload(models.ProjectMembership.user)).filter_by(project_id=meeting.project_id).all()
        for m in pms:
            m_dict = {
                "user_id": m.user_id,
                "name": m.user.name,
                "email": m.user.email,
                "role": m.role,
                "status": m.status,
                "requested_at": m.requested_at,
                "decided_at": m.decided_at,
                "revoked_at": m.revoked_at,
            }
            if m.status == "pending":
                if membership.role == "head":
                    pending_requests.append(m_dict)
            else:
                project_members.append(m_dict)
    else:
        mms = db.query(models.MeetingMembership).options(joinedload(models.MeetingMembership.user)).filter_by(meeting_id=meeting_id).all()
        for m in mms:
            m_dict = {
                "user_id": m.user_id,
                "name": m.user.name,
                "email": m.user.email,
                "role": m.role,
                "status": m.status,
                "requested_at": m.requested_at,
                "decided_at": m.decided_at,
            }
            if m.status == "pending":
                if membership.role == "head":
                    pending_requests.append(m_dict)
            else:
                project_members.append(m_dict)

    # Decisions: project-wide confirmed decisions
    if meeting.project_id:
        decisions_q = db.query(models.Decision).options(
            joinedload(models.Decision.original_meeting),
            joinedload(models.Decision.meeting),
            joinedload(models.Decision.created_by_user),
            joinedload(models.Decision.updated_by_user),
        ).filter_by(project_id=meeting.project_id, is_published=True).order_by(models.Decision.created_at.asc(), models.Decision.id.asc()).all()
    else:
        decisions_q = db.query(models.Decision).options(
            joinedload(models.Decision.original_meeting),
            joinedload(models.Decision.meeting),
            joinedload(models.Decision.created_by_user),
            joinedload(models.Decision.updated_by_user),
        ).filter_by(meeting_id=meeting_id, is_published=True).order_by(models.Decision.created_at.asc(), models.Decision.id.asc()).all()

    formatted_decisions = []
    for d in decisions_q:
        h_cnt = db.query(models.DecisionHistory).filter_by(decision_id=d.id).count()
        orig_session_num = d.original_meeting.session_number if d.original_meeting else None
        current_session_num = d.meeting.session_number if d.meeting else orig_session_num
        formatted_decisions.append({
            "id": d.id,
            "project_id": d.project_id,
            "meeting_id": d.meeting_id,
            "meeting_title": d.meeting.title if d.meeting else None,
            "meeting_session_number": current_session_num,
            "original_meeting_id": d.original_meeting_id,
            "original_meeting_title": d.original_meeting.title if d.original_meeting else None,
            "original_meeting_session_number": orig_session_num,
            "topic": d.topic,
            "decision_text": d.decision_text,
            "reason": d.reason,
            "issue": d.issue,
            "owner": d.owner,
            "status": d.status,
            "evidence_quote": d.evidence_quote,
            "evidence_speaker": d.evidence_speaker,
            "evidence_timestamp": d.evidence_timestamp,
            "is_published": d.is_published,
            "version": d.version or 1,
            "previous_version_id": d.previous_version_id,
            "created_at": d.created_at,
            "created_by_id": d.created_by_id,
            "created_by_name": d.created_by_user.name if d.created_by_user else None,
            "updated_at": d.updated_at,
            "updated_by_id": d.updated_by_id,
            "updated_by_name": d.updated_by_user.name if d.updated_by_user else None,
            "history_count": h_cnt,
        })

    # Key Points and transcript are strictly temporary meeting-specific content; closed meetings return empty
    if meeting.status == "closed":
        key_points = []
        transcript_out = ""
    else:
        key_points = db.query(models.KeyPoint).filter_by(meeting_id=meeting_id).order_by(models.KeyPoint.created_at.asc(), models.KeyPoint.id.asc()).all()
        transcript_out = meeting.transcript

    past_meetings = []
    if meeting.project_id:
        p_meetings = db.query(models.Meeting).filter_by(project_id=meeting.project_id).order_by(models.Meeting.session_number.asc(), models.Meeting.created_at.asc(), models.Meeting.id.asc()).all()
        past_meetings = [{
            "id": pm.id,
            "session_number": pm.session_number or (idx + 1),
            "title": pm.title,
            "status": pm.status or "active",
            "created_at": pm.created_at,
            "closed_at": pm.closed_at,
            "is_current": (pm.id == meeting.id),
        } for idx, pm in enumerate(p_meetings)]
    else:
        past_meetings = [{
            "id": meeting.id,
            "session_number": meeting.session_number or 1,
            "title": meeting.title,
            "status": meeting.status or "active",
            "created_at": meeting.created_at,
            "closed_at": meeting.closed_at,
            "is_current": True,
        }]

    # Pre-grouped decisions by meeting session
    decisions_by_meeting = []
    for pm in past_meetings:
        pm_id = pm["id"]
        pm_decisions = [
            d for d in formatted_decisions
            if (d["meeting_id"] == pm_id) or (d["original_meeting_id"] == pm_id and (not d["meeting_id"] or d["meeting_id"] == pm_id))
        ]
        decisions_by_meeting.append({
            "session_id": pm["id"],
            "session_number": pm["session_number"],
            "session_title": pm["title"],
            "session_status": pm["status"],
            "created_at": pm["created_at"],
            "closed_at": pm["closed_at"],
            "is_current": pm["is_current"],
            "decisions": pm_decisions,
        })

    # Action items and unresolved discussions
    if meeting.project_id:
        action_items = db.query(models.ActionItem).filter_by(project_id=meeting.project_id).order_by(models.ActionItem.created_at.asc(), models.ActionItem.id.asc()).all()
        unresolved_discussions = db.query(models.UnresolvedDiscussion).filter_by(project_id=meeting.project_id).order_by(models.UnresolvedDiscussion.created_at.asc(), models.UnresolvedDiscussion.id.asc()).all()
    else:
        action_items = db.query(models.ActionItem).filter_by(meeting_id=meeting.id).order_by(models.ActionItem.created_at.asc(), models.ActionItem.id.asc()).all()
        unresolved_discussions = db.query(models.UnresolvedDiscussion).filter_by(meeting_id=meeting.id).order_by(models.UnresolvedDiscussion.created_at.asc(), models.UnresolvedDiscussion.id.asc()).all()

    # Track decision changes across meetings / audit
    decision_changes = []
    for d in formatted_decisions:
        if (d.get("version") or 1) > 1 or d.get("status") in ("Modified", "Superseded"):
            hist = db.query(models.DecisionHistory).filter_by(decision_id=d["id"]).order_by(models.DecisionHistory.version.asc()).first()
            old_text = hist.decision_text if hist else "Previous decision"
            decision_changes.append({
                "topic": d["topic"],
                "change_type": d["status"] if d["status"] in ("Modified", "Superseded") else "Modified",
                "old_decision_text": old_text,
                "new_decision_text": d["decision_text"],
                "reason": d.get("reason") or "Updated decision",
                "meeting_session_number": d.get("meeting_session_number"),
                "previous_session_number": d.get("original_meeting_session_number") or 1,
                "evidence_quote": d.get("evidence_quote"),
                "evidence_speaker": d.get("evidence_speaker"),
                "evidence_timestamp": d.get("evidence_timestamp"),
            })

    if meeting.status == "active" and meeting.transcript.strip():
        pmem = get_project_memory(db, meeting.project_id, meeting.id)
        live_ctx = analyze_contextual_meeting_intelligence(meeting.transcript, pmem, force=True)
        for ch in live_ctx.get("decision_changes", []):
            if not any(dc["topic"].lower() == ch["topic"].lower() and dc["change_type"].lower() == ch["change_type"].lower() for dc in decision_changes):
                ch_copy = dict(ch)
                ch_copy["meeting_session_number"] = meeting.session_number or 1
                decision_changes.append(ch_copy)

    closed_by_user = db.query(models.User).filter_by(id=meeting.closed_by_id).first() if meeting.closed_by_id else None
    credits_low = is_claude_credits_exhausted()
    engine_type = "local_fallback" if (credits_low or not ANTHROPIC_API_KEY) else "claude"

    return {
        "id": meeting.id,
        "session_number": meeting.session_number or 1,
        "title": meeting.title,
        "meeting_code": project.project_code if project else meeting.meeting_code,
        "transcript": transcript_out,
        "status": meeting.status or "active",
        "created_at": meeting.created_at,
        "closed_at": meeting.closed_at,
        "closed_by_name": closed_by_user.name if closed_by_user else None,
        "project_id": meeting.project_id,
        "project_title": project.title if project else meeting.title,
        "role": membership.role,
        "members": project_members,
        "pending_requests": pending_requests,
        "decisions": formatted_decisions,
        "decisions_by_meeting": decisions_by_meeting,
        "key_points": key_points,
        "action_items": action_items,
        "unresolved_discussions": unresolved_discussions,
        "decision_changes": decision_changes,
        "past_meetings": past_meetings,
        "engine": engine_type,
        "credits_exhausted": credits_low,
    }

@app.post("/meetings/join-request")
def request_to_join_by_code(payload: schemas.JoinRequestIn, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    code = payload.code.strip().upper()
    if not code:
        raise HTTPException(status_code=422, detail="Enter a valid meeting code.")

    project = db.query(models.Project).filter(func.upper(models.Project.project_code) == code).first()
    if project:
        existing_pm = db.query(models.ProjectMembership).filter_by(project_id=project.id, user_id=user.id).first()
        if existing_pm:
            if existing_pm.status == "revoked":
                raise HTTPException(status_code=403, detail="Your access to this project has been revoked by the project host.")
            if existing_pm.status == "approved":
                return {"status": "approved", "message": "You already have access."}
            if existing_pm.status == "pending":
                return {"status": "pending", "message": "Your request is already waiting for approval."}
            existing_pm.status = "pending"
            existing_pm.requested_at = datetime.utcnow()
            existing_pm.decided_at = None
        else:
            db.add(models.ProjectMembership(project_id=project.id, user_id=user.id, role="member", status="pending"))
        db.commit()
        return {"status": "pending", "message": "Join request sent to the project head."}

    meeting = db.query(models.Meeting).filter(func.upper(models.Meeting.meeting_code) == code).first()
    if not meeting:
        raise HTTPException(status_code=404, detail="Meeting code is incorrect or does not exist.")
    existing = membership_for(db, meeting.id, user.id)
    if existing:
        if existing.status == "revoked":
            raise HTTPException(status_code=403, detail="Your access has been revoked.")
        if existing.status == "approved":
            return {"status": "approved", "message": "You already have access."}
        if existing.status == "pending":
            return {"status": "pending", "message": "Your request is already waiting for approval."}
        existing.status = "pending"
        existing.requested_at = datetime.utcnow()
        existing.decided_at = None
    else:
        db.add(models.MeetingMembership(meeting_id=meeting.id, user_id=user.id, role="member", status="pending"))
    db.commit()
    return {"status": "pending", "message": "Join request sent to the meeting head."}

@app.post("/meetings/{meeting_id}/join-request")
def request_to_join(meeting_id: int, payload: schemas.JoinRequestIn, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting = require_meeting(db, meeting_id)
    valid_code = (meeting.meeting_code or "")
    if meeting.project_id:
        proj = db.query(models.Project).filter_by(id=meeting.project_id).first()
        if proj: valid_code = proj.project_code

    if not valid_code or not secrets.compare_digest(valid_code.upper(), payload.code.strip().upper()):
        raise HTTPException(status_code=404, detail="Meeting code is incorrect.")

    if meeting.project_id:
        pm = db.query(models.ProjectMembership).filter_by(project_id=meeting.project_id, user_id=user.id).first()
        if pm:
            if pm.status == "revoked":
                raise HTTPException(status_code=403, detail="Your access to this project has been revoked.")
            if pm.status == "approved":
                return {"status": "approved", "message": "You already have access."}
            if pm.status == "pending":
                return {"status": "pending", "message": "Your request is already waiting for approval."}
            pm.status = "pending"
            pm.requested_at = datetime.utcnow()
            pm.decided_at = None
        else:
            db.add(models.ProjectMembership(project_id=meeting.project_id, user_id=user.id, role="member", status="pending"))
        db.commit()
        return {"status": "pending", "message": "Join request sent to the project head."}

    existing = membership_for(db, meeting_id, user.id)
    if existing:
        if existing.status == "revoked":
            raise HTTPException(status_code=403, detail="Your access has been revoked.")
        if existing.status == "approved":
            return {"status": "approved", "message": "You already have access."}
        if existing.status == "pending":
            return {"status": "pending", "message": "Your request is already waiting for approval."}
        existing.status = "pending"
        existing.requested_at = datetime.utcnow()
        existing.decided_at = None
    else:
        db.add(models.MeetingMembership(meeting_id=meeting_id, user_id=user.id, role="member", status="pending"))
    db.commit()
    return {"status": "pending", "message": "Join request sent to the meeting head."}

@app.post("/meetings/{meeting_id}/join-requests/{request_user_id}/{action}")
def decide_join_request(meeting_id: int, request_user_id: int, action: str, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    if action not in ("approve", "reject"):
        raise HTTPException(status_code=404, detail="Action must be approve or reject.")
    meeting, membership = require_meeting_access(db, meeting_id, user, required_role="head")

    updated = False
    if meeting.project_id:
        req_pm = db.query(models.ProjectMembership).filter_by(project_id=meeting.project_id, user_id=request_user_id).first()
        if req_pm and req_pm.role != "head" and req_pm.status == "pending":
            req_pm.status = "approved" if action == "approve" else "rejected"
            req_pm.decided_at = datetime.utcnow()
            updated = True

    req_mm = membership_for(db, meeting_id, request_user_id)
    if req_mm and req_mm.role != "head" and req_mm.status == "pending":
        req_mm.status = "approved" if action == "approve" else "rejected"
        req_mm.decided_at = datetime.utcnow()
        updated = True

    if not updated:
        raise HTTPException(status_code=404, detail="Pending join request not found.")

    db.commit()
    return {"status": "approved" if action == "approve" else "rejected"}

@app.post("/projects/{project_id}/members/{target_user_id}/revoke")
@app.post("/meetings/{meeting_id}/members/{target_user_id}/revoke")
def revoke_member_access(target_user_id: int, project_id: Optional[int] = None, meeting_id: Optional[int] = None, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    if target_user_id == user.id:
        raise HTTPException(status_code=400, detail="You cannot revoke your own host access.")

    resolved_pid = project_id
    if not resolved_pid and meeting_id:
        meeting = require_meeting(db, meeting_id)
        resolved_pid = meeting.project_id

    if resolved_pid:
        require_project_membership(db, resolved_pid, user, required_role="head")
        target_pm = db.query(models.ProjectMembership).filter_by(project_id=resolved_pid, user_id=target_user_id).first()
        if not target_pm:
            raise HTTPException(status_code=404, detail="Member not found in this project.")
        if target_pm.role == "head":
            raise HTTPException(status_code=400, detail="Cannot revoke project head access.")
        target_pm.status = "revoked"
        target_pm.revoked_at = datetime.utcnow()

        # Update all meeting memberships in this project
        proj_m_ids = [m.id for m in db.query(models.Meeting.id).filter_by(project_id=resolved_pid).all()]
        if proj_m_ids:
            db.query(models.MeetingMembership).filter(
                models.MeetingMembership.meeting_id.in_(proj_m_ids),
                models.MeetingMembership.user_id == target_user_id
            ).update({"status": "revoked"}, synchronize_session=False)

        db.commit()
        return {"status": "revoked", "user_id": target_user_id, "message": "Project access revoked immediately."}
    elif meeting_id:
        require_meeting_access(db, meeting_id, user, required_role="head")
        target_mm = membership_for(db, meeting_id, target_user_id)
        if not target_mm:
            raise HTTPException(status_code=404, detail="Member not found.")
        target_mm.status = "revoked"
        db.commit()
        return {"status": "revoked", "user_id": target_user_id, "message": "Access revoked immediately."}
    else:
        raise HTTPException(status_code=400, detail="Project ID or Meeting ID required.")

@app.post("/projects/{project_id}/members/{target_user_id}/restore")
def restore_member_access(project_id: int, target_user_id: int, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_project_membership(db, project_id, user, required_role="head")
    target_pm = db.query(models.ProjectMembership).filter_by(project_id=project_id, user_id=target_user_id).first()
    if not target_pm:
        raise HTTPException(status_code=404, detail="Member not found in this project.")
    target_pm.status = "approved"
    target_pm.decided_at = datetime.utcnow()
    target_pm.revoked_at = None

    proj_m_ids = [m.id for m in db.query(models.Meeting.id).filter_by(project_id=project_id).all()]
    if proj_m_ids:
        db.query(models.MeetingMembership).filter(
            models.MeetingMembership.meeting_id.in_(proj_m_ids),
            models.MeetingMembership.user_id == target_user_id
        ).update({"status": "approved"}, synchronize_session=False)

    db.commit()
    return {"status": "approved", "user_id": target_user_id, "message": "Access restored successfully."}

@app.delete("/meetings/{meeting_id}")
def delete_meeting(meeting_id: int, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting, membership = require_meeting_access(db, meeting_id, user, required_role="head")
    db.delete(meeting)
    db.commit()
    return {"status": "deleted", "id": meeting_id}

_speech_recognizer = sr.Recognizer()

@app.post("/meetings/{meeting_id}/transcribe")
async def transcribe_meeting_audio(
    meeting_id: int,
    file: UploadFile = File(...),
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    require_meeting_access(db, meeting_id, user, require_active=True)

    content = await file.read()
    if not content or len(content) < 200:
        return {"text": "", "empty": True}

    try:
        audio_io = io.BytesIO(content)
        with sr.AudioFile(audio_io) as source:
            audio_data = _speech_recognizer.record(source)
            text_out = _speech_recognizer.recognize_google(audio_data, language="en-US")
            return {"text": text_out.strip(), "empty": False}
    except sr.UnknownValueError:
        return {"text": "", "empty": True}
    except sr.RequestError as e:
        return {"text": "", "error": f"Speech service unavailable: {e}"}
    except Exception as e:
        return {"text": "", "error": str(e)}

@app.post("/meetings/{meeting_id}/contributions")
def add_contribution(meeting_id: int, payload: schemas.ContributionIn, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting, membership = require_meeting_access(db, meeting_id, user, require_active=True)
    stamp = datetime.utcnow().strftime("%H:%M:%S")
    clean = payload.text.strip()
    if not clean:
        raise HTTPException(status_code=422, detail="Message cannot be empty.")

    norm_text = normalize_transcript(clean)
    lines = [l.strip() for l in norm_text.splitlines() if l.strip()]
    has_speaker_headers = any(re.match(r"^(?:\[[\d:]+\]\s*)?[A-Za-z0-9_\s\.\-]+?(?:\s*\([^)]*\))?\s*:\s*.+$", l) for l in lines)

    if has_speaker_headers:
        formatted_lines = []
        for l in lines:
            m = re.match(r"^(?:\[(?P<ts>[\d:]+)\]\s*)?(?P<sp>[A-Za-z0-9_\s\.\-]+?(?:\s*\([^)]*\))?)\s*:\s*(?P<msg>.+)$", l)
            if m:
                s_ts = m.group("ts") or stamp
                s_sp = re.sub(r"\s*\([^)]*\)", "", m.group("sp")).strip() or m.group("sp").strip()
                formatted_lines.append(f"[{s_ts}] {s_sp}: {m.group('msg').strip()}")
            else:
                formatted_lines.append(f"[{stamp}] {user.name}: {l}")
        new_block = "\n".join(formatted_lines)
        meeting.transcript = (meeting.transcript.rstrip() + "\n" if meeting.transcript.strip() else "") + new_block
        line = new_block
    else:
        single_clean = " ".join(clean.split())
        line = f"[{stamp}] {user.name}: {single_clean}"
        meeting.transcript = (meeting.transcript.rstrip() + "\n" if meeting.transcript.strip() else "") + line

    existing_topics = [
        row[0] for row in db.query(models.Decision.topic).filter(
            models.Decision.project_id == meeting.project_id,
            models.Decision.is_published == True
        ).distinct().all()
    ]
    pmem = get_project_memory(db, meeting.project_id, meeting.id)
    insights = analyze_message_insights(line, existing_topics, full_transcript=meeting.transcript, project_memory=pmem)

    created_key_points = 0
    if insights.get("summary_generated"):
        existing_kps = db.query(models.KeyPoint).filter_by(meeting_id=meeting_id).order_by(models.KeyPoint.id.asc()).all()
        existing_sigs = [((kp.speaker or "").casefold(), re.sub(r"\W+", " ", kp.point_text.casefold()).strip()) for kp in existing_kps]
        new_raw = insights.get("key_points", [])
        new_sigs = [((item.get("speaker") or "").casefold(), re.sub(r"\W+", " ", str(item.get("point") or item.get("point_text") or "").casefold()).strip()) for item in new_raw if (item.get("point") or item.get("point_text"))]

        if existing_sigs != new_sigs:
            db.query(models.KeyPoint).filter_by(meeting_id=meeting_id).delete(synchronize_session=False)
            seen_points = set()
            for item in new_raw:
                point_text = " ".join(str(item.get("point") or item.get("point_text") or "").split()).strip()
                point_speaker = " ".join(str(item.get("speaker") or "").split()).strip()
                point_timestamp = str(item.get("timestamp") or "").strip() or None
                if not point_text:
                    continue
                clean_speaker = re.sub(r"\s*\([^)]*\)", "", point_speaker).strip() or user.name
                signature = (clean_speaker.casefold(), re.sub(r"\W+", " ", point_text.casefold()).strip())
                if signature in seen_points:
                    continue
                seen_points.add(signature)
                db.add(models.KeyPoint(meeting_id=meeting.id, speaker=clean_speaker, point_text=point_text, evidence_quote=item.get("evidence_quote") or None, timestamp=point_timestamp))
                created_key_points += 1
        else:
            created_key_points = len(existing_kps)

    # Persist/sync Action Items
    extracted_actions = insights.get("action_items", [])
    if extracted_actions:
        existing_actions = db.query(models.ActionItem).filter_by(meeting_id=meeting.id).all()
        existing_act_sigs = {re.sub(r"\W+", " ", a.task_description.casefold()).strip() for a in existing_actions}
        for ai in extracted_actions:
            sig = re.sub(r"\W+", " ", ai["task_description"].casefold()).strip()
            if sig not in existing_act_sigs:
                existing_act_sigs.add(sig)
                db.add(models.ActionItem(
                    project_id=meeting.project_id,
                    meeting_id=meeting.id,
                    decision_id=None,
                    task_description=ai["task_description"],
                    owner=ai.get("owner") or "Unassigned",
                    deadline=ai.get("deadline") or "Unspecified",
                    priority=ai.get("priority") or "Medium",
                    status="Pending",
                    topic=ai.get("topic"),
                    dependency=ai.get("dependency"),
                    evidence_quote=ai.get("evidence_quote"),
                    evidence_speaker=ai.get("evidence_speaker"),
                    evidence_timestamp=ai.get("evidence_timestamp"),
                    confidence=ai.get("confidence") or "High",
                ))

    # Persist/sync Unresolved Discussions & Conflicts
    extracted_conflicts = insights.get("unresolved_discussions", [])
    if extracted_conflicts:
        existing_conflicts = db.query(models.UnresolvedDiscussion).filter_by(meeting_id=meeting.id).all()
        existing_conf_sigs = {re.sub(r"\W+", " ", c.summary.casefold()).strip() for c in existing_conflicts}
        for uc in extracted_conflicts:
            sig = re.sub(r"\W+", " ", uc["summary"].casefold()).strip()
            if sig not in existing_conf_sigs:
                existing_conf_sigs.add(sig)
                db.add(models.UnresolvedDiscussion(
                    project_id=meeting.project_id,
                    meeting_id=meeting.id,
                    topic=uc.get("topic") or "General Discussion",
                    conflict_type=uc.get("conflict_type") or "Disagreement",
                    summary=uc["summary"],
                    speaker_a=uc.get("speaker_a"),
                    claim_a=uc.get("claim_a"),
                    speaker_b=uc.get("speaker_b"),
                    claim_b=uc.get("claim_b"),
                    evidence_quote=uc.get("evidence_quote"),
                    evidence_speaker=uc.get("evidence_speaker"),
                    evidence_timestamp=uc.get("evidence_timestamp"),
                    status="Unresolved",
                    resolution_suggestion=uc.get("resolution_suggestion"),
                ))

    db.commit()
    return {
        "status": "added",
        "speaker": user.name,
        "timestamp": stamp,
        "key_points_created": created_key_points,
        "key_points_status": insights.get("status"),
        "key_points_message": insights.get("message"),
        "key_points_error": insights.get("error"),
        "engine": insights.get("engine", "local_fallback" if is_claude_credits_exhausted() else "claude"),
        "credits_exhausted": insights.get("credits_exhausted", is_claude_credits_exhausted()),
    }

@app.post("/meetings/{meeting_id}/check-pending-decisions")
def check_pending_decisions(meeting_id: int, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting, membership = require_meeting_access(db, meeting_id, user, required_role="head")
    if meeting.status == "closed":
        return {"is_closed": True, "has_pending": False, "pending_key_points": []}

    current_kps = db.query(models.KeyPoint).filter_by(meeting_id=meeting.id).all()
    existing_decisions = db.query(models.Decision).filter_by(project_id=meeting.project_id, is_published=True).all()

    existing_sigs = set()
    for d in existing_decisions:
        if d.decision_text:
            existing_sigs.add(re.sub(r"\W+", " ", d.decision_text.casefold()).strip())
        if d.evidence_quote:
            existing_sigs.add(re.sub(r"\W+", " ", d.evidence_quote.casefold()).strip())

    pending = []
    for kp in current_kps:
        kp_sig = re.sub(r"\W+", " ", kp.point_text.casefold()).strip()
        if kp_sig not in existing_sigs:
            pending.append({
                "id": kp.id,
                "meeting_id": kp.meeting_id,
                "speaker": kp.speaker,
                "point_text": kp.point_text,
                "timestamp": kp.timestamp,
                "evidence_quote": kp.evidence_quote,
            })

    return {
        "is_closed": False,
        "has_pending": len(pending) > 0,
        "pending_key_points": pending,
        "total_key_points": len(current_kps),
        "published_decisions_count": len(existing_decisions),
    }

@app.post("/meetings/{meeting_id}/close")
def close_meeting(meeting_id: int, payload: schemas.CloseMeetingIn, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting, membership = require_meeting_access(db, meeting_id, user, required_role="head")
    if meeting.status == "closed":
        return {"status": "already_closed", "message": "Meeting is already closed."}

    added_decisions = 0
    if payload.update_decisions:
        pmem = get_project_memory(db, meeting.project_id, meeting.id)
        ctx_res = analyze_contextual_meeting_intelligence(meeting.transcript, pmem, force=True)
        rejected_sigs = {re.sub(r"\W+", " ", r.get("decision_text", "").casefold()).strip() for r in ctx_res.get("decisions", []) if r.get("status") == "Rejected"}

        # Handle decision modifications/supersessions across meetings
        for change in ctx_res.get("decision_changes", []):
            if change.get("change_type") in ("Modified", "Superseded"):
                prev_dec = db.query(models.Decision).filter(
                    models.Decision.project_id == meeting.project_id,
                    func.lower(models.Decision.topic) == change["topic"].lower(),
                    models.Decision.is_published == True,
                ).order_by(models.Decision.version.desc()).first()
                if prev_dec and prev_dec.status == "Active":
                    prev_dec.status = "Superseded"
                    db.add(models.DecisionHistory(
                        decision_id=prev_dec.id,
                        project_id=meeting.project_id,
                        meeting_id=prev_dec.meeting_id,
                        topic=prev_dec.topic,
                        decision_text=prev_dec.decision_text,
                        reason=prev_dec.reason,
                        issue=prev_dec.issue,
                        owner=prev_dec.owner,
                        status="Superseded",
                        evidence_quote=prev_dec.evidence_quote,
                        evidence_speaker=prev_dec.evidence_speaker,
                        evidence_timestamp=prev_dec.evidence_timestamp,
                        version=prev_dec.version or 1,
                        created_at=prev_dec.created_at,
                        recorded_at=datetime.utcnow(),
                        updated_by_id=user.id,
                    ))
                    new_v_dec = models.Decision(
                        project_id=meeting.project_id,
                        meeting_id=meeting.id,
                        original_meeting_id=prev_dec.original_meeting_id or prev_dec.meeting_id,
                        topic=prev_dec.topic,
                        decision_text=change["new_decision_text"],
                        reason=change.get("reason") or f"Modified in Meeting {meeting.session_number}",
                        issue=None,
                        owner=change.get("evidence_speaker") or user.name,
                        status="Active",
                        evidence_quote=change.get("evidence_quote") or change["new_decision_text"],
                        evidence_speaker=change.get("evidence_speaker") or user.name,
                        evidence_timestamp=change.get("evidence_timestamp"),
                        is_published=True,
                        version=(prev_dec.version or 1) + 1,
                        previous_version_id=prev_dec.id,
                        created_by_id=user.id,
                        updated_by_id=user.id,
                        created_at=datetime.utcnow(),
                        updated_at=datetime.utcnow(),
                    )
                    db.add(new_v_dec)
                    db.flush()
                    db.add(models.DecisionHistory(
                        decision_id=new_v_dec.id,
                        project_id=meeting.project_id,
                        meeting_id=meeting.id,
                        topic=new_v_dec.topic,
                        decision_text=new_v_dec.decision_text,
                        reason=new_v_dec.reason,
                        issue=new_v_dec.issue,
                        owner=new_v_dec.owner,
                        status="Active",
                        evidence_quote=new_v_dec.evidence_quote,
                        evidence_speaker=new_v_dec.evidence_speaker,
                        evidence_timestamp=new_v_dec.evidence_timestamp,
                        version=new_v_dec.version,
                        created_at=new_v_dec.created_at,
                        recorded_at=datetime.utcnow(),
                        updated_by_id=user.id,
                    ))
                    added_decisions += 1

        current_kps = db.query(models.KeyPoint).filter_by(meeting_id=meeting.id).all()
        existing_decisions = db.query(models.Decision).filter_by(project_id=meeting.project_id, is_published=True).all()
        existing_sigs = set()
        for d in existing_decisions:
            if d.decision_text:
                existing_sigs.add(re.sub(r"\W+", " ", d.decision_text.casefold()).strip())
            if d.evidence_quote:
                existing_sigs.add(re.sub(r"\W+", " ", d.evidence_quote.casefold()).strip())

        for kp in current_kps:
            kp_sig = re.sub(r"\W+", " ", kp.point_text.casefold()).strip()
            # Do NOT add already existing decisions or rejected suggestions to Decisions Taken
            if kp_sig in existing_sigs:
                continue
            if kp.point_text.lower().startswith("rejected") or kp.point_text.lower().startswith("suggested:"):
                continue
            if kp_sig in rejected_sigs or any(rej in kp_sig for rej in rejected_sigs if len(rej) > 5):
                continue
            existing_sigs.add(kp_sig)

            topic = "Key Point"
            if ":" in kp.point_text:
                prefix, remainder = kp.point_text.split(":", 1)
                if len(prefix.strip()) < 30 and len(remainder.strip()) > 5:
                    topic = prefix.strip()

            new_decision = models.Decision(
                project_id=meeting.project_id,
                meeting_id=meeting.id,
                original_meeting_id=meeting.id,
                topic=topic,
                decision_text=kp.point_text,
                reason=f"Confirmed upon meeting closure by host {user.name}",
                issue=None,
                owner=kp.speaker,
                status="Active",
                evidence_quote=kp.evidence_quote or kp.point_text,
                evidence_speaker=kp.speaker,
                evidence_timestamp=kp.timestamp,
                is_published=True,
                version=1,
                created_by_id=user.id,
                updated_by_id=user.id,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
            db.add(new_decision)
            db.flush()

            db.add(models.DecisionHistory(
                decision_id=new_decision.id,
                project_id=meeting.project_id,
                meeting_id=meeting.id,
                topic=new_decision.topic,
                decision_text=new_decision.decision_text,
                reason=new_decision.reason,
                issue=new_decision.issue,
                owner=new_decision.owner,
                status="Active",
                evidence_quote=new_decision.evidence_quote,
                evidence_speaker=new_decision.evidence_speaker,
                evidence_timestamp=new_decision.evidence_timestamp,
                version=1,
                created_at=new_decision.created_at,
                recorded_at=datetime.utcnow(),
                updated_by_id=user.id,
            ))
            added_decisions += 1

    # Clear temporary transcript and key points from the closed meeting
    meeting.transcript = ""
    db.query(models.KeyPoint).filter_by(meeting_id=meeting.id).delete(synchronize_session=False)

    meeting.status = "closed"
    meeting.closed_at = datetime.utcnow()
    meeting.closed_by_id = user.id
    db.commit()

    return {
        "status": "closed",
        "decisions_updated": payload.update_decisions,
        "decisions_added": added_decisions,
        "message": "Meeting closed successfully." + (f" {added_decisions} decision(s) added." if added_decisions else "")
    }

@app.post("/meetings/{meeting_id}/refresh-summary")
def refresh_meeting_summary(meeting_id: int, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting, membership = require_meeting_access(db, meeting_id, user, require_active=True)
    if not meeting.transcript or not meeting.transcript.strip():
        raise HTTPException(status_code=400, detail="Cannot generate Key Points from an empty transcript. Add some messages first.")

    pmem = get_project_memory(db, meeting.project_id, meeting.id)
    ctx_res = analyze_contextual_meeting_intelligence(meeting.transcript, pmem, force=True)

    points = ctx_res.get("key_points", [])
    db.query(models.KeyPoint).filter_by(meeting_id=meeting_id).delete(synchronize_session=False)
    seen_points = set()
    created_count = 0
    for item in points:
        point_text = " ".join(str(item.get("point") or item.get("point_text") or "").split()).strip()
        point_speaker = " ".join(str(item.get("speaker") or "").split()).strip()
        point_timestamp = str(item.get("timestamp") or "").strip() or None
        if not point_text:
            continue
        clean_speaker = re.sub(r"\s*\([^)]*\)", "", point_speaker).strip() or user.name
        signature = (clean_speaker.casefold(), re.sub(r"\W+", " ", point_text.casefold()).strip())
        if signature in seen_points:
            continue
        seen_points.add(signature)
        db.add(models.KeyPoint(meeting_id=meeting.id, speaker=clean_speaker, point_text=point_text, evidence_quote=item.get("evidence_quote") or None, timestamp=point_timestamp))
        created_count += 1

    # Update Action Items
    act_items = ctx_res.get("action_items", [])
    if act_items:
        db.query(models.ActionItem).filter_by(meeting_id=meeting.id).delete(synchronize_session=False)
        seen_act = set()
        for ai in act_items:
            sig = re.sub(r"\W+", " ", ai["task_description"].casefold()).strip()
            if sig in seen_act:
                continue
            seen_act.add(sig)
            db.add(models.ActionItem(
                project_id=meeting.project_id,
                meeting_id=meeting.id,
                decision_id=None,
                task_description=ai["task_description"],
                owner=ai.get("owner") or "Unassigned",
                deadline=ai.get("deadline") or "Unspecified",
                priority=ai.get("priority") or "Medium",
                status="Pending",
                topic=ai.get("topic"),
                dependency=ai.get("dependency"),
                evidence_quote=ai.get("evidence_quote"),
                evidence_speaker=ai.get("evidence_speaker"),
                evidence_timestamp=ai.get("evidence_timestamp"),
                confidence=ai.get("confidence") or "High",
            ))

    # Update Unresolved Discussions & Conflicts
    unres = ctx_res.get("unresolved_discussions", [])
    if unres:
        db.query(models.UnresolvedDiscussion).filter_by(meeting_id=meeting.id).delete(synchronize_session=False)
        seen_unres = set()
        for uc in unres:
            sig = re.sub(r"\W+", " ", uc["summary"].casefold()).strip()
            if sig in seen_unres:
                continue
            seen_unres.add(sig)
            db.add(models.UnresolvedDiscussion(
                project_id=meeting.project_id,
                meeting_id=meeting.id,
                topic=uc.get("topic") or "General Discussion",
                conflict_type=uc.get("conflict_type") or "Disagreement",
                summary=uc["summary"],
                speaker_a=uc.get("speaker_a"),
                claim_a=uc.get("claim_a"),
                speaker_b=uc.get("speaker_b"),
                claim_b=uc.get("claim_b"),
                evidence_quote=uc.get("evidence_quote"),
                evidence_speaker=uc.get("evidence_speaker"),
                evidence_timestamp=uc.get("evidence_timestamp"),
                status="Unresolved",
                resolution_suggestion=uc.get("resolution_suggestion"),
            ))

    db.commit()

    return {
        "status": "success",
        "key_points_created": created_count,
        "action_items_created": len(act_items),
        "unresolved_discussions_created": len(unres),
        "engine": ctx_res.get("engine", "claude"),
        "credits_exhausted": ctx_res.get("credits_exhausted", is_claude_credits_exhausted()),
        "message": f"Successfully generated {created_count} key point(s), {len(act_items)} action item(s), and {len(unres)} discussion alert(s) from complete transcript."
    }

@app.put("/meetings/{meeting_id}/key-points")
def update_meeting_key_points(
    meeting_id: int,
    payload: schemas.KeyPointsListIn,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    meeting, membership = require_meeting_access(db, meeting_id, user, required_role="head", require_active=True)

    db.query(models.KeyPoint).filter_by(meeting_id=meeting_id).delete(synchronize_session=False)
    seen_points = set()
    saved = []
    for item in payload.key_points:
        clean_text = " ".join(item.point_text.split()).strip()
        if not clean_text:
            continue
        clean_speaker = re.sub(r"\s*\([^)]*\)", "", item.speaker or "").strip() or user.name
        sig = (clean_speaker.casefold(), re.sub(r"\W+", " ", clean_text.casefold()).strip())
        if sig in seen_points:
            continue
        seen_points.add(sig)
        stamp = (item.timestamp or "").strip() or None
        kp = models.KeyPoint(
            meeting_id=meeting.id,
            speaker=clean_speaker,
            point_text=clean_text,
            evidence_quote=item.evidence_quote or clean_text,
            timestamp=stamp,
        )
        db.add(kp)
        saved.append(kp)

    db.commit()
    for kp in saved:
        db.refresh(kp)

    return {
        "status": "success",
        "key_points": [
            {
                "id": kp.id,
                "meeting_id": kp.meeting_id,
                "speaker": kp.speaker,
                "point_text": kp.point_text,
                "evidence_quote": kp.evidence_quote,
                "timestamp": kp.timestamp,
                "created_at": kp.created_at,
            }
            for kp in saved
        ],
        "count": len(saved),
        "message": f"Saved {len(saved)} key point(s).",
    }

@app.post("/meetings/{meeting_id}/publish-key-points")
def publish_meeting_key_points(
    meeting_id: int,
    payload: Optional[schemas.KeyPointsListIn] = None,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    meeting, membership = require_meeting_access(db, meeting_id, user, required_role="head", require_active=True)

    if payload is not None and payload.key_points:
        db.query(models.KeyPoint).filter_by(meeting_id=meeting_id).delete(synchronize_session=False)
        seen_points = set()
        for item in payload.key_points:
            clean_text = " ".join(item.point_text.split()).strip()
            if not clean_text:
                continue
            clean_speaker = re.sub(r"\s*\([^)]*\)", "", item.speaker or "").strip() or user.name
            sig = (clean_speaker.casefold(), re.sub(r"\W+", " ", clean_text.casefold()).strip())
            if sig in seen_points:
                continue
            seen_points.add(sig)
            stamp = (item.timestamp or "").strip() or None
            db.add(models.KeyPoint(
                meeting_id=meeting.id,
                speaker=clean_speaker,
                point_text=clean_text,
                evidence_quote=item.evidence_quote or clean_text,
                timestamp=stamp,
            ))
        db.commit()

    current_kps = db.query(models.KeyPoint).filter_by(meeting_id=meeting_id).order_by(models.KeyPoint.id.asc()).all()
    existing_decisions = db.query(models.Decision).filter_by(project_id=meeting.project_id, is_published=True).all()
    existing_sigs = set()
    for d in existing_decisions:
        if d.decision_text:
            existing_sigs.add(re.sub(r"\W+", " ", d.decision_text.casefold()).strip())
        if d.evidence_quote:
            existing_sigs.add(re.sub(r"\W+", " ", d.evidence_quote.casefold()).strip())

    pmem = get_project_memory(db, meeting.project_id, meeting.id)
    ctx_res = analyze_contextual_meeting_intelligence(meeting.transcript or " ".join(kp.point_text for kp in current_kps), pmem, force=True)
    rejected_sigs = {re.sub(r"\W+", " ", r.get("decision_text", "").casefold()).strip() for r in ctx_res.get("decisions", []) if r.get("status") == "Rejected"}

    synced_count = 0
    new_decisions = []
    for kp in current_kps:
        kp_sig = re.sub(r"\W+", " ", kp.point_text.casefold()).strip()
        if kp_sig in existing_sigs:
            continue
        if kp.point_text.lower().startswith("rejected") or kp.point_text.lower().startswith("suggested:"):
            continue
        if kp_sig in rejected_sigs or any(rej in kp_sig for rej in rejected_sigs if len(rej) > 5):
            continue
        existing_sigs.add(kp_sig)

        topic = "Key Point"
        if ":" in kp.point_text:
            prefix, remainder = kp.point_text.split(":", 1)
            if len(prefix.strip()) < 30 and len(remainder.strip()) > 5:
                topic = prefix.strip()

        new_decision = models.Decision(
            project_id=meeting.project_id,
            meeting_id=meeting.id,
            original_meeting_id=meeting.id,
            topic=topic,
            decision_text=kp.point_text,
            reason=f"Published from Key Points by host {user.name}",
            issue=None,
            owner=kp.speaker,
            status="Active",
            evidence_quote=kp.evidence_quote or kp.point_text,
            evidence_speaker=kp.speaker,
            evidence_timestamp=kp.timestamp,
            is_published=True,
            version=1,
            created_by_id=user.id,
            updated_by_id=user.id,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(new_decision)
        db.flush()

        db.add(models.DecisionHistory(
            decision_id=new_decision.id,
            project_id=meeting.project_id,
            meeting_id=meeting.id,
            topic=new_decision.topic,
            decision_text=new_decision.decision_text,
            reason=new_decision.reason,
            issue=new_decision.issue,
            owner=new_decision.owner,
            status="Active",
            evidence_quote=new_decision.evidence_quote,
            evidence_speaker=new_decision.evidence_speaker,
            evidence_timestamp=new_decision.evidence_timestamp,
            version=1,
            created_at=new_decision.created_at,
            recorded_at=datetime.utcnow(),
            updated_by_id=user.id,
        ))
        new_decisions.append(new_decision)
        synced_count += 1

    db.commit()
    for d in new_decisions:
        db.refresh(d)

    return {
        "status": "success",
        "key_points_count": len(current_kps),
        "decisions_added": synced_count,
        "total_decisions": len(existing_decisions) + synced_count,
        "message": f"Key Points published and synced to Decisions Taken ({synced_count} new decision(s) added)."
    }

@app.put("/meetings/{meeting_id}")
def update_meeting(meeting_id: int, payload: schemas.MeetingUpdate, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting, membership = require_meeting_access(db, meeting_id, user, required_role="head", require_active=True)
    if payload.transcript is not None:
        raise HTTPException(status_code=403, detail="Meeting transcript is append-only. Send a message instead of editing it.")
    if payload.title is not None:
        meeting.title = payload.title.strip()
    db.commit()
    db.refresh(meeting)
    return {"id": meeting.id, "title": meeting.title, "transcript": meeting.transcript}

@app.get("/meetings/{meeting_id}/members")
def list_members(meeting_id: int, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting, membership = require_meeting_access(db, meeting_id, user)
    if meeting.project_id:
        q = db.query(models.ProjectMembership).options(joinedload(models.ProjectMembership.user)).filter_by(project_id=meeting.project_id)
        if membership.role != "head":
            q = q.filter_by(status="approved")
        return [{
            "user_id": m.user_id,
            "name": m.user.name,
            "email": m.user.email,
            "role": m.role,
            "status": m.status,
            "requested_at": m.requested_at,
            "decided_at": m.decided_at,
            "revoked_at": m.revoked_at,
        } for m in q.all()]
    else:
        q = db.query(models.MeetingMembership).options(joinedload(models.MeetingMembership.user)).filter_by(meeting_id=meeting_id)
        if membership.role != "head":
            q = q.filter_by(status="approved")
        return [{
            "user_id": m.user_id,
            "name": m.user.name,
            "email": m.user.email,
            "role": m.role,
            "status": m.status,
            "requested_at": m.requested_at,
            "decided_at": m.decided_at,
        } for m in q.all()]

@app.post("/meetings/{meeting_id}/analyze")
def analyze_meeting(meeting_id: int, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting, membership = require_meeting_access(db, meeting_id, user, required_role="head", require_active=True)
    if not meeting.transcript.strip():
        raise HTTPException(status_code=400, detail="Add a transcript before analyzing this meeting.")

    pmem = get_project_memory(db, meeting.project_id, meeting.id)
    ctx_res = analyze_contextual_meeting_intelligence(meeting.transcript, pmem, force=True)

    # 1. Update Key Points
    kp_points = ctx_res.get("key_points", [])
    if kp_points:
        db.query(models.KeyPoint).filter_by(meeting_id=meeting_id).delete(synchronize_session=False)
        seen_points = set()
        transcript_speakers = {re.sub(r"\s*\([^)]*\)", "", match.group(1)).strip().casefold() for match in re.finditer(r"(?:^|\n)(?:\[\d{2}:\d{2}(?::\d{2})?\]\s*)?([^:\n]+):\s*", meeting.transcript)}
        for item in kp_points:
            point_text = " ".join(str(item.get("point") or item.get("point_text") or "").split()).strip()
            point_speaker = " ".join(str(item.get("speaker") or "").split()).strip()
            point_timestamp = str(item.get("timestamp") or "").strip() or None
            if not point_text:
                continue
            clean_speaker = re.sub(r"\s*\([^)]*\)", "", point_speaker).strip()
            matched = None
            for ts in transcript_speakers:
                if clean_speaker.casefold() == ts or clean_speaker.casefold() in ts or ts in clean_speaker.casefold():
                    matched = clean_speaker
                    break
            point_speaker = matched or point_speaker or user.name
            signature = (point_speaker.casefold(), re.sub(r"\W+", " ", point_text.casefold()).strip())
            if signature in seen_points:
                continue
            seen_points.add(signature)
            db.add(models.KeyPoint(meeting_id=meeting.id, speaker=point_speaker, point_text=point_text, evidence_quote=item.get("evidence_quote") or None, timestamp=point_timestamp))

    # 2. Update Action Items
    act_items = ctx_res.get("action_items", [])
    if act_items:
        db.query(models.ActionItem).filter_by(meeting_id=meeting.id).delete(synchronize_session=False)
        seen_act = set()
        for ai in act_items:
            sig = re.sub(r"\W+", " ", ai["task_description"].casefold()).strip()
            if sig in seen_act:
                continue
            seen_act.add(sig)
            db.add(models.ActionItem(
                project_id=meeting.project_id,
                meeting_id=meeting.id,
                decision_id=None,
                task_description=ai["task_description"],
                owner=ai.get("owner") or "Unassigned",
                deadline=ai.get("deadline") or "Unspecified",
                priority=ai.get("priority") or "Medium",
                status="Pending",
                topic=ai.get("topic"),
                dependency=ai.get("dependency"),
                evidence_quote=ai.get("evidence_quote"),
                evidence_speaker=ai.get("evidence_speaker"),
                evidence_timestamp=ai.get("evidence_timestamp"),
                confidence=ai.get("confidence") or "High",
            ))

    # 3. Update Unresolved Discussions & Conflicts
    unres = ctx_res.get("unresolved_discussions", [])
    if unres:
        db.query(models.UnresolvedDiscussion).filter_by(meeting_id=meeting.id).delete(synchronize_session=False)
        seen_unres = set()
        for uc in unres:
            sig = re.sub(r"\W+", " ", uc["summary"].casefold()).strip()
            if sig in seen_unres:
                continue
            seen_unres.add(sig)
            db.add(models.UnresolvedDiscussion(
                project_id=meeting.project_id,
                meeting_id=meeting.id,
                topic=uc.get("topic") or "General Discussion",
                conflict_type=uc.get("conflict_type") or "Disagreement",
                summary=uc["summary"],
                speaker_a=uc.get("speaker_a"),
                claim_a=uc.get("claim_a"),
                speaker_b=uc.get("speaker_b"),
                claim_b=uc.get("claim_b"),
                evidence_quote=uc.get("evidence_quote"),
                evidence_speaker=uc.get("evidence_speaker"),
                evidence_timestamp=uc.get("evidence_timestamp"),
                status="Unresolved",
                resolution_suggestion=uc.get("resolution_suggestion"),
            ))

    db.commit()
    return {
        "status": "analyzed",
        "key_points_created": len(kp_points),
        "action_items_created": len(act_items),
        "unresolved_discussions_created": len(unres),
        "decisions_identified": len(ctx_res.get("decisions", [])),
        "decision_changes_identified": len(ctx_res.get("decision_changes", [])),
        "message": f"Contextual intelligence complete: {len(kp_points)} key point(s), {len(act_items)} action item(s), and {len(unres)} discussion alert(s) generated.",
    }

@app.get("/meetings/{meeting_id}/contextual-intelligence")
def get_meeting_contextual_intelligence(meeting_id: int, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    meeting, membership = require_meeting_access(db, meeting_id, user)
    pmem = get_project_memory(db, meeting.project_id, meeting.id)
    return analyze_contextual_meeting_intelligence(meeting.transcript, pmem, force=True)

@app.put("/action-items/{item_id}", response_model=schemas.ActionItemOut)
def update_action_item(
    item_id: int,
    payload: schemas.ActionItemUpdate,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ai = db.query(models.ActionItem).filter_by(id=item_id).first()
    if not ai:
        raise HTTPException(status_code=404, detail="Action item not found.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(ai, key, value)
    ai.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(ai)
    return ai

@app.put("/unresolved-discussions/{conflict_id}", response_model=schemas.UnresolvedDiscussionOut)
def update_unresolved_discussion(
    conflict_id: int,
    payload: schemas.UnresolvedDiscussionUpdate,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ud = db.query(models.UnresolvedDiscussion).filter_by(id=conflict_id).first()
    if not ud:
        raise HTTPException(status_code=404, detail="Discussion conflict not found.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(ud, key, value)
    ud.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(ud)
    return ud

@app.put("/decisions/{decision_id}", response_model=schemas.DecisionOut)
def update_decision(decision_id: int, payload: schemas.DecisionUpdate, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    decision = db.query(models.Decision).filter_by(id=decision_id).first()
    if not decision:
        raise HTTPException(status_code=404, detail="Decision not found.")

    if decision.project_id:
        require_project_membership(db, decision.project_id, user, required_role="head")
    elif decision.meeting_id:
        require_meeting_access(db, decision.meeting_id, user, required_role="head")

    # Record previous version in DecisionHistory
    db.add(models.DecisionHistory(
        decision_id=decision.id,
        project_id=decision.project_id or 0,
        meeting_id=decision.original_meeting_id or decision.meeting_id,
        topic=decision.topic,
        decision_text=decision.decision_text,
        reason=decision.reason,
        issue=decision.issue,
        owner=decision.owner,
        status=decision.status,
        evidence_quote=decision.evidence_quote,
        evidence_speaker=decision.evidence_speaker,
        evidence_timestamp=decision.evidence_timestamp,
        version=decision.version or 1,
        created_at=decision.created_at,
        recorded_at=datetime.utcnow(),
        updated_by_id=user.id,
    ))

    for key, value in payload.model_dump(exclude_unset=True).items():
        if key == "status" and value not in ("Active", "Modified", "Superseded", "Unresolved", "Completed"):
            raise HTTPException(status_code=422, detail="Invalid decision status.")
        setattr(decision, key, value)

    decision.version = (decision.version or 1) + 1
    decision.updated_by_id = user.id
    decision.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(decision)

    history_cnt = db.query(models.DecisionHistory).filter_by(decision_id=decision.id).count()
    return {
        "id": decision.id,
        "project_id": decision.project_id,
        "meeting_id": decision.meeting_id,
        "original_meeting_id": decision.original_meeting_id,
        "original_meeting_title": decision.original_meeting.title if decision.original_meeting else None,
        "topic": decision.topic,
        "decision_text": decision.decision_text,
        "reason": decision.reason,
        "issue": decision.issue,
        "owner": decision.owner,
        "status": decision.status,
        "evidence_quote": decision.evidence_quote,
        "evidence_speaker": decision.evidence_speaker,
        "evidence_timestamp": decision.evidence_timestamp,
        "is_published": decision.is_published,
        "version": decision.version,
        "previous_version_id": decision.previous_version_id,
        "created_at": decision.created_at,
        "created_by_id": decision.created_by_id,
        "created_by_name": decision.created_by_user.name if decision.created_by_user else None,
        "updated_at": decision.updated_at,
        "updated_by_id": decision.updated_by_id,
        "updated_by_name": decision.updated_by_user.name if decision.updated_by_user else None,
        "history_count": history_cnt,
    }

@app.get("/decisions/{decision_id}/history", response_model=List[schemas.DecisionHistoryOut])
def get_decision_history(decision_id: int, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    decision = db.query(models.Decision).filter_by(id=decision_id).first()
    if not decision:
        raise HTTPException(status_code=404, detail="Decision not found.")

    if decision.project_id:
        require_project_membership(db, decision.project_id, user)
    elif decision.meeting_id:
        require_meeting_access(db, decision.meeting_id, user)

    history_rows = db.query(models.DecisionHistory).options(
        joinedload(models.DecisionHistory.updated_by_user)
    ).filter_by(decision_id=decision.id).order_by(models.DecisionHistory.recorded_at.desc()).all()

    return [{
        "id": h.id,
        "decision_id": h.decision_id,
        "project_id": h.project_id,
        "meeting_id": h.meeting_id,
        "topic": h.topic,
        "decision_text": h.decision_text,
        "reason": h.reason,
        "issue": h.issue,
        "owner": h.owner,
        "status": h.status,
        "evidence_quote": h.evidence_quote,
        "evidence_speaker": h.evidence_speaker,
        "evidence_timestamp": h.evidence_timestamp,
        "version": h.version,
        "created_at": h.created_at,
        "recorded_at": h.recorded_at,
        "updated_by_name": h.updated_by_user.name if h.updated_by_user else None,
    } for h in history_rows]

@app.get("/decisions/history/{topic}")
def decision_history(topic: str, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    approved_pms = db.query(models.ProjectMembership).filter_by(user_id=user.id, status="approved").all()
    approved_proj_ids = [pm.project_id for pm in approved_pms]
    approved_mms = db.query(models.MeetingMembership).filter_by(user_id=user.id, status="approved").all()
    approved_m_ids = [mm.meeting_id for mm in approved_mms]

    decisions = db.query(models.Decision).filter(
        models.Decision.topic == topic,
        (models.Decision.project_id.in_(approved_proj_ids)) | (models.Decision.meeting_id.in_(approved_m_ids)),
        models.Decision.is_published == True
    ).order_by(models.Decision.created_at.asc(), models.Decision.id.asc()).all()

    if not decisions:
        raise HTTPException(status_code=404, detail="No accessible decisions found for that topic.")
    return decisions

@app.get("/dashboard")
def dashboard(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    approved_pms = db.query(models.ProjectMembership).filter_by(user_id=user.id, status="approved").all()
    approved_proj_ids = [pm.project_id for pm in approved_pms]
    approved_mms = db.query(models.MeetingMembership).filter_by(user_id=user.id, status="approved").all()
    approved_m_ids = [mm.meeting_id for mm in approved_mms]

    if not approved_proj_ids and not approved_m_ids:
        return {"total_meetings": 0, "total_decisions": 0, "open_issues": 0, "topics": []}

    meetings_count = db.query(models.Meeting).filter(
        (models.Meeting.project_id.in_(approved_proj_ids)) | (models.Meeting.id.in_(approved_m_ids))
    ).count()

    decisions_q = db.query(models.Decision).filter(
        (models.Decision.project_id.in_(approved_proj_ids)) | (models.Decision.meeting_id.in_(approved_m_ids)),
        models.Decision.is_published == True
    )

    total_decisions = decisions_q.count()
    open_issues = decisions_q.filter(models.Decision.issue.isnot(None), models.Decision.status.in_(["Active", "Unresolved"])).count()
    topics = [t[0] for t in decisions_q.with_entities(models.Decision.topic).distinct().all() if t[0]]

    return {
        "total_meetings": meetings_count,
        "total_decisions": total_decisions,
        "open_issues": open_issues,
        "topics": topics,
    }

@app.delete("/reset")
def reset_all(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    owned_projs = [pm.project_id for pm in db.query(models.ProjectMembership).filter_by(user_id=user.id, role="head", status="approved").all()]
    owned_meetings = [mm.meeting_id for mm in db.query(models.MeetingMembership).filter_by(user_id=user.id, role="head", status="approved").all()]

    if owned_projs:
        db.query(models.DecisionHistory).filter(models.DecisionHistory.project_id.in_(owned_projs)).delete(synchronize_session=False)
        db.query(models.Decision).filter(models.Decision.project_id.in_(owned_projs)).delete(synchronize_session=False)
        db.query(models.KeyPoint).filter(models.KeyPoint.meeting_id.in_(
            db.query(models.Meeting.id).filter(models.Meeting.project_id.in_(owned_projs))
        )).delete(synchronize_session=False)
        db.query(models.MeetingMembership).filter(models.MeetingMembership.meeting_id.in_(
            db.query(models.Meeting.id).filter(models.Meeting.project_id.in_(owned_projs))
        )).delete(synchronize_session=False)
        db.query(models.Meeting).filter(models.Meeting.project_id.in_(owned_projs)).delete(synchronize_session=False)
        db.query(models.ProjectMembership).filter(models.ProjectMembership.project_id.in_(owned_projs)).delete(synchronize_session=False)
        db.query(models.Project).filter(models.Project.id.in_(owned_projs)).delete(synchronize_session=False)
        db.commit()

    return {"status": "cleared", "projects_removed": len(owned_projs)}
