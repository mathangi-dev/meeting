from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field, ConfigDict

class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=128)

class LoginIn(BaseModel):
    email: str
    password: str

class UserOut(BaseModel):
    id: int
    name: str
    email: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

class AuthOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut

class MeetingCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    transcript: str = ""
    project_id: Optional[int] = None

class ProjectCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)

class ContributionIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)

class JoinRequestIn(BaseModel):
    code: str = Field(min_length=6, max_length=24)

class MeetingUpdate(BaseModel):
    title: Optional[str] = None
    transcript: Optional[str] = None

class CloseMeetingIn(BaseModel):
    update_decisions: bool = False

class DecisionUpdate(BaseModel):
    topic: Optional[str] = None
    decision_text: Optional[str] = None
    reason: Optional[str] = None
    issue: Optional[str] = None
    owner: Optional[str] = None
    status: Optional[str] = None

class DecisionHistoryOut(BaseModel):
    id: int
    decision_id: int
    project_id: int
    meeting_id: Optional[int] = None
    topic: str
    decision_text: str
    reason: Optional[str] = None
    issue: Optional[str] = None
    owner: Optional[str] = None
    status: str
    evidence_quote: Optional[str] = None
    evidence_speaker: Optional[str] = None
    evidence_timestamp: Optional[str] = None
    version: int = 1
    created_at: datetime
    recorded_at: datetime
    updated_by_name: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)

class DecisionOut(BaseModel):
    id: int
    project_id: Optional[int] = None
    meeting_id: Optional[int] = None
    meeting_title: Optional[str] = None
    meeting_session_number: Optional[int] = None
    original_meeting_id: Optional[int] = None
    original_meeting_title: Optional[str] = None
    original_meeting_session_number: Optional[int] = None
    topic: str
    decision_text: str
    reason: Optional[str] = None
    issue: Optional[str] = None
    owner: Optional[str] = None
    status: str
    evidence_quote: Optional[str] = None
    evidence_speaker: Optional[str] = None
    evidence_timestamp: Optional[str] = None
    is_published: bool = True
    version: int = 1
    previous_version_id: Optional[int] = None
    created_at: datetime
    created_by_id: Optional[int] = None
    created_by_name: Optional[str] = None
    updated_at: Optional[datetime] = None
    updated_by_id: Optional[int] = None
    updated_by_name: Optional[str] = None
    history_count: int = 0
    model_config = ConfigDict(from_attributes=True)

class KeyPointItemIn(BaseModel):
    id: Optional[int] = None
    speaker: str = Field(min_length=1, max_length=120)
    point_text: str = Field(min_length=1)
    timestamp: Optional[str] = None
    evidence_quote: Optional[str] = None

class KeyPointsListIn(BaseModel):
    key_points: List[KeyPointItemIn] = []

class KeyPointOut(BaseModel):
    id: int
    meeting_id: int
    speaker: str
    point_text: str
    evidence_quote: Optional[str] = None
    timestamp: Optional[str] = None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

class MemberOut(BaseModel):
    user_id: int
    name: str
    email: str
    role: str
    status: str
    requested_at: Optional[datetime] = None
    decided_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)

class ActionItemOut(BaseModel):
    id: int
    project_id: Optional[int] = None
    meeting_id: Optional[int] = None
    decision_id: Optional[int] = None
    task_description: str
    owner: str = "Unassigned"
    deadline: str = "Unspecified"
    priority: str = "Medium"
    status: str = "Pending"
    topic: Optional[str] = None
    dependency: Optional[str] = None
    evidence_quote: Optional[str] = None
    evidence_speaker: Optional[str] = None
    evidence_timestamp: Optional[str] = None
    confidence: str = "High"
    created_at: datetime
    updated_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)

class ActionItemUpdate(BaseModel):
    task_description: Optional[str] = None
    owner: Optional[str] = None
    deadline: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None
    topic: Optional[str] = None
    dependency: Optional[str] = None

class UnresolvedDiscussionOut(BaseModel):
    id: int
    project_id: Optional[int] = None
    meeting_id: Optional[int] = None
    topic: str
    conflict_type: str = "Disagreement"
    summary: str
    speaker_a: Optional[str] = None
    claim_a: Optional[str] = None
    speaker_b: Optional[str] = None
    claim_b: Optional[str] = None
    evidence_quote: Optional[str] = None
    evidence_speaker: Optional[str] = None
    evidence_timestamp: Optional[str] = None
    status: str = "Unresolved"
    resolution_suggestion: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)

class UnresolvedDiscussionUpdate(BaseModel):
    status: Optional[str] = None
    resolution_suggestion: Optional[str] = None

class DecisionChangeOut(BaseModel):
    topic: str
    change_type: str
    old_decision_text: Optional[str] = None
    new_decision_text: str
    reason: Optional[str] = None
    meeting_session_number: Optional[int] = None
    previous_session_number: Optional[int] = None
    evidence_quote: Optional[str] = None
    evidence_speaker: Optional[str] = None
    evidence_timestamp: Optional[str] = None

class MeetingOut(BaseModel):
    id: int
    session_number: int = 1
    title: str
    meeting_code: Optional[str] = None
    transcript: str
    status: str = "active"
    created_at: datetime
    closed_at: Optional[datetime] = None
    closed_by_name: Optional[str] = None
    project_id: Optional[int] = None
    project_title: Optional[str] = None
    decisions: List[DecisionOut] = []
    decisions_by_meeting: List[dict] = []
    past_meetings: List[dict] = []
    key_points: List[KeyPointOut] = []
    action_items: List[ActionItemOut] = []
    unresolved_discussions: List[UnresolvedDiscussionOut] = []
    decision_changes: List[dict] = []
    model_config = ConfigDict(from_attributes=True)

class DashboardOut(BaseModel):
    total_meetings: int
    total_decisions: int
    open_issues: int
    topics: List[str]
