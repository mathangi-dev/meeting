from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, UniqueConstraint, Boolean
from sqlalchemy.orm import relationship
from database import Base

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(512), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    memberships = relationship("MeetingMembership", back_populates="user", cascade="all, delete-orphan")
    project_memberships = relationship("ProjectMembership", back_populates="user", cascade="all, delete-orphan")

class SessionToken(Base):
    __tablename__ = "session_tokens"
    id = Column(Integer, primary_key=True)
    token_hash = Column(String(64), unique=True, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

class Project(Base):
    __tablename__ = "projects"
    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False)
    project_code = Column(String(24), unique=True, index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)

    created_by = relationship("User", foreign_keys=[created_by_id])
    meetings = relationship("Meeting", back_populates="project", cascade="all, delete-orphan", order_by="Meeting.created_at.desc()")
    memberships = relationship("ProjectMembership", back_populates="project", cascade="all, delete-orphan")
    decisions = relationship("Decision", back_populates="project", cascade="all, delete-orphan", order_by="Decision.created_at.asc()")
    action_items = relationship("ActionItem", back_populates="project", cascade="all, delete-orphan", order_by="ActionItem.created_at.asc()")
    unresolved_discussions = relationship("UnresolvedDiscussion", back_populates="project", cascade="all, delete-orphan", order_by="UnresolvedDiscussion.created_at.asc()")

class ProjectMembership(Base):
    __tablename__ = "project_memberships"
    __table_args__ = (UniqueConstraint("project_id", "user_id", name="uq_project_user"),)
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(20), nullable=False, default="member") # head | member
    status = Column(String(20), nullable=False, default="pending") # pending | approved | rejected | revoked
    requested_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    decided_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)

    project = relationship("Project", back_populates="memberships")
    user = relationship("User", back_populates="project_memberships")

class Meeting(Base):
    __tablename__ = "meetings"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    session_number = Column(Integer, default=1, nullable=False)
    title = Column(String, nullable=False)
    meeting_code = Column(String(20), index=True, nullable=True)
    transcript = Column(Text, nullable=False, default="")
    status = Column(String(20), default="active", nullable=False) # active | closed
    created_at = Column(DateTime, default=datetime.utcnow)
    closed_at = Column(DateTime, nullable=True)
    closed_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    project = relationship("Project", back_populates="meetings")
    closed_by = relationship("User", foreign_keys=[closed_by_id])
    decisions = relationship("Decision", foreign_keys="Decision.meeting_id", back_populates="meeting", cascade="all, delete-orphan")
    action_items = relationship("ActionItem", foreign_keys="ActionItem.meeting_id", back_populates="meeting", cascade="all, delete-orphan")
    unresolved_discussions = relationship("UnresolvedDiscussion", foreign_keys="UnresolvedDiscussion.meeting_id", back_populates="meeting", cascade="all, delete-orphan")
    key_points = relationship("KeyPoint", back_populates="meeting", cascade="all, delete-orphan")
    memberships = relationship("MeetingMembership", back_populates="meeting", cascade="all, delete-orphan")

class MeetingMembership(Base):
    __tablename__ = "meeting_memberships"
    __table_args__ = (UniqueConstraint("meeting_id", "user_id", name="uq_meeting_user"),)
    id = Column(Integer, primary_key=True)
    meeting_id = Column(Integer, ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(20), nullable=False, default="member") # head | member
    status = Column(String(20), nullable=False, default="pending") # pending | approved | rejected | revoked
    requested_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    decided_at = Column(DateTime, nullable=True)

    meeting = relationship("Meeting", back_populates="memberships")
    user = relationship("User", back_populates="memberships")

class Decision(Base):
    __tablename__ = "decisions"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    meeting_id = Column(Integer, ForeignKey("meetings.id"), nullable=True)
    original_meeting_id = Column(Integer, ForeignKey("meetings.id", ondelete="SET NULL"), nullable=True, index=True)
    topic = Column(String, index=True)
    decision_text = Column(String)
    reason = Column(Text, nullable=True)
    issue = Column(Text, nullable=True)
    owner = Column(String, nullable=True)
    status = Column(String, default="Active") # Active | Modified | Superseded | Unresolved | Completed
    evidence_quote = Column(Text, nullable=True)
    evidence_speaker = Column(String, nullable=True)
    evidence_timestamp = Column(String, nullable=True)
    is_published = Column(Boolean, default=True, nullable=False)
    version = Column(Integer, default=1, nullable=False)
    previous_version_id = Column(Integer, ForeignKey("decisions.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    updated_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    meeting = relationship("Meeting", foreign_keys=[meeting_id], back_populates="decisions")
    original_meeting = relationship("Meeting", foreign_keys=[original_meeting_id])
    project = relationship("Project", back_populates="decisions")
    created_by_user = relationship("User", foreign_keys=[created_by_id])
    updated_by_user = relationship("User", foreign_keys=[updated_by_id])
    history = relationship("DecisionHistory", back_populates="decision", cascade="all, delete-orphan", order_by="DecisionHistory.recorded_at.desc()")

class DecisionHistory(Base):
    __tablename__ = "decision_history"
    id = Column(Integer, primary_key=True, index=True)
    decision_id = Column(Integer, ForeignKey("decisions.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    meeting_id = Column(Integer, ForeignKey("meetings.id", ondelete="SET NULL"), nullable=True)
    topic = Column(String, index=True)
    decision_text = Column(String)
    reason = Column(Text, nullable=True)
    issue = Column(Text, nullable=True)
    owner = Column(String, nullable=True)
    status = Column(String, default="Active")
    evidence_quote = Column(Text, nullable=True)
    evidence_speaker = Column(String, nullable=True)
    evidence_timestamp = Column(String, nullable=True)
    version = Column(Integer, default=1, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    recorded_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    decision = relationship("Decision", back_populates="history")
    updated_by_user = relationship("User", foreign_keys=[updated_by_id])

class KeyPoint(Base):
    __tablename__ = "key_points"
    id = Column(Integer, primary_key=True, index=True)
    meeting_id = Column(Integer, ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False, index=True)
    speaker = Column(String(120), nullable=False)
    point_text = Column(Text, nullable=False)
    evidence_quote = Column(Text, nullable=True)
    timestamp = Column(String(20), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    meeting = relationship("Meeting", back_populates="key_points")

class ActionItem(Base):
    __tablename__ = "action_items"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    meeting_id = Column(Integer, ForeignKey("meetings.id", ondelete="CASCADE"), nullable=True, index=True)
    decision_id = Column(Integer, ForeignKey("decisions.id", ondelete="SET NULL"), nullable=True)
    task_description = Column(Text, nullable=False)
    owner = Column(String(120), default="Unassigned", nullable=False)
    deadline = Column(String(120), default="Unspecified", nullable=False)
    priority = Column(String(20), default="Medium", nullable=False) # High | Medium | Low
    status = Column(String(20), default="Pending", nullable=False)   # Pending | In Progress | Completed
    topic = Column(String(200), nullable=True)
    dependency = Column(Text, nullable=True)
    evidence_quote = Column(Text, nullable=True)
    evidence_speaker = Column(String(120), nullable=True)
    evidence_timestamp = Column(String(20), nullable=True)
    confidence = Column(String(20), default="High", nullable=False) # High | Medium | Low
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    meeting = relationship("Meeting", foreign_keys=[meeting_id], back_populates="action_items")
    project = relationship("Project", foreign_keys=[project_id], back_populates="action_items")
    decision = relationship("Decision", foreign_keys=[decision_id])

class UnresolvedDiscussion(Base):
    __tablename__ = "unresolved_discussions"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    meeting_id = Column(Integer, ForeignKey("meetings.id", ondelete="CASCADE"), nullable=True, index=True)
    topic = Column(String(200), nullable=False)
    conflict_type = Column(String(50), default="Disagreement", nullable=False) # Disagreement | Conflicting Deadlines | Contradicting Past Decision | Open Question
    summary = Column(Text, nullable=False)
    speaker_a = Column(String(120), nullable=True)
    claim_a = Column(Text, nullable=True)
    speaker_b = Column(String(120), nullable=True)
    claim_b = Column(Text, nullable=True)
    evidence_quote = Column(Text, nullable=True)
    evidence_speaker = Column(String(120), nullable=True)
    evidence_timestamp = Column(String(20), nullable=True)
    status = Column(String(30), default="Unresolved", nullable=False) # Unresolved | In Discussion | Resolved
    resolution_suggestion = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    meeting = relationship("Meeting", foreign_keys=[meeting_id], back_populates="unresolved_discussions")
    project = relationship("Project", foreign_keys=[project_id], back_populates="unresolved_discussions")
