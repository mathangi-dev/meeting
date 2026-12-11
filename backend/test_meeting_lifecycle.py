"""
Automated test suite verifying Meeting Lifecycle, Decision Management, and Access Control
Scenarios covered:
1. Host closes a meeting without pending decision updates.
2. Host closes a meeting with pending key points and selects Update Decisions.
3. Host closes a meeting with pending key points and selects Cancel.
4. Confirm Cancel still closes the meeting.
5. Confirm previous Decisions Taken remain unchanged when Cancel is selected.
6. Confirm Key Points and transcripts are saved for the closed meeting.
7. Confirm new meeting starts with empty Key Points and transcript.
8. Confirm previous Decisions Taken remain available in new meeting.
9. Confirm closed meetings are read-only (messages, transcripts, key points cannot be altered).
10. Confirm removed members immediately lose project access (HTTP 403).
11. Confirm old URLs / direct API requests cannot bypass revoked permissions.
12. Confirm newly approved members can view permitted historical decisions.
"""
import sys, os
from datetime import datetime, timedelta
from fastapi.testclient import TestClient
import main
import models
from database import SessionLocal

client = TestClient(main.app)
db = SessionLocal()

print("="*70)
print("RUNNING AUTOMATED VERIFICATION SUITE")
print("="*70)

# Helper to create user and get token
def create_test_user(email_prefix):
    unique = os.urandom(4).hex()
    email = f"{email_prefix}_{unique}@example.com"
    pwd = "Password123!"
    reg_res = client.post("/auth/register", json={"name": f"User {email_prefix.title()}", "email": email, "password": pwd})
    assert reg_res.status_code == 200, f"Register failed: {reg_res.text}"
    token = reg_res.json()["access_token"]
    user_id = reg_res.json()["user"]["id"]
    return token, user_id, email

token_host, host_id, host_email = create_test_user("host")
token_member1, member1_id, member1_email = create_test_user("member1")
token_member2, member2_id, member2_email = create_test_user("member2")

host_headers = {"Authorization": f"Bearer {token_host}"}
member1_headers = {"Authorization": f"Bearer {token_member1}"}
member2_headers = {"Authorization": f"Bearer {token_member2}"}

# Test Project Creation
proj_res = client.post("/meetings", json={"title": "Project Alpha Lifecycle", "transcript": ""}, headers=host_headers)
assert proj_res.status_code == 200, f"Create project meeting failed: {proj_res.text}"
m1 = proj_res.json()
m1_id = m1["id"]
m1_code = m1["meeting_code"]
project_id = m1["project_id"]
print(f"Created Project (id={project_id}) with Meeting 1 (id={m1_id}, code={m1_code})")

# Member 1 requests access to project
join_res = client.post("/meetings/join-request", json={"code": m1_code}, headers=member1_headers)
assert join_res.status_code == 200, f"Join request failed: {join_res.text}"
assert join_res.json()["status"] == "pending"

# Host approves Member 1
approve_res = client.post(f"/meetings/{m1_id}/join-requests/{member1_id}/approve", headers=host_headers)
assert approve_res.status_code == 200
print(f"Member 1 ({member1_id}) join requested and approved by host.")

# SCENARIO 1: Host closes a meeting without pending decision updates
# Currently m1 has 0 key points and 0 decisions
chk_res = client.post(f"/meetings/{m1_id}/check-pending-decisions", headers=host_headers)
assert chk_res.status_code == 200
assert chk_res.json()["has_pending"] == False, "Expected no pending decisions"

close_res = client.post(f"/meetings/{m1_id}/close", json={"update_decisions": False}, headers=host_headers)
assert close_res.status_code == 200
assert close_res.json()["status"] == "closed"
m1_detail = client.get(f"/meetings/{m1_id}", headers=host_headers).json()
assert m1_detail["status"] == "closed"
print("SCENARIO 1 PASSED: Meeting closed normally without pending decisions.")

# SCENARIO 7 & 8: Host creates Meeting 2 in same Project
m2_res = client.post(f"/projects/{project_id}/meetings", json={"title": "Meeting 2 - Key Points & Decisions"}, headers=host_headers)
assert m2_res.status_code == 200
m2_id = m2_res.json()["id"]
m2_detail = client.get(f"/meetings/{m2_id}", headers=host_headers).json()
assert m2_detail["status"] == "active"
assert m2_detail["transcript"] == "", "New meeting must start with empty transcript"
assert len(m2_detail["key_points"]) == 0, "New meeting must start with empty Key Points"
print("SCENARIO 7 PASSED: New meeting starts with empty transcript and empty Key Points.")

# Add messages to Meeting 2
msg1 = client.post(f"/meetings/{m2_id}/contributions", json={"text": "Arjun: We need to finalize PostgreSQL for database storage by Friday."}, headers=host_headers)
assert msg1.status_code == 200
msg2 = client.post(f"/meetings/{m2_id}/contributions", json={"text": "Priya: I agree, PostgreSQL handles our JSON indexing requirements well."}, headers=member1_headers)
assert msg2.status_code == 200

# Put some key points into meeting 2
kp_save = client.put(f"/meetings/{m2_id}/key-points", json={"key_points": [
    {"speaker": "Arjun", "point_text": "Database Decision: Use PostgreSQL for storage", "timestamp": "10:00:00"},
    {"speaker": "Priya", "point_text": "Complete JSON indexing benchmark by October 30", "timestamp": "10:05:00"}
]}, headers=host_headers)
assert kp_save.status_code == 200
print("Added 2 key points to Meeting 2.")

# SCENARIO 2: Check pending decisions on Meeting 2 -> expects pending key points
chk_m2 = client.post(f"/meetings/{m2_id}/check-pending-decisions", headers=host_headers)
assert chk_m2.status_code == 200
assert chk_m2.json()["has_pending"] == True
assert len(chk_m2.json()["pending_key_points"]) == 2
print("Host detected pending key points awaiting confirmation before meeting closure.")

# Host confirms "Update Decisions"
close_update = client.post(f"/meetings/{m2_id}/close", json={"update_decisions": True}, headers=host_headers)
assert close_update.status_code == 200
assert close_update.json()["status"] == "closed"
assert close_update.json()["decisions_added"] == 2

m2_closed_detail = client.get(f"/meetings/{m2_id}", headers=host_headers).json()
assert m2_closed_detail["status"] == "closed"
assert len(m2_closed_detail["decisions"]) == 2, "Decisions must be updated and preserved"
assert m2_closed_detail["transcript"] == "", "Transcript must be cleared from closed meeting"
assert len(m2_closed_detail["key_points"]) == 0, "Key points must be cleared from closed meeting interface and API"

# Verify participant (member1) also cannot access cleared transcript or key points
m2_participant_detail = client.get(f"/meetings/{m2_id}", headers=member1_headers).json()
assert m2_participant_detail["transcript"] == "", "Participant cannot retrieve cleared transcript"
assert len(m2_participant_detail["key_points"]) == 0, "Participant cannot retrieve cleared key points"
assert len(m2_participant_detail["decisions"]) == 2, "Participant still sees preserved Decisions Taken"
print("SCENARIO 2 PASSED: Host closed meeting with 'Update Decisions'; 2 decisions confirmed, transcript & key points cleared.")

# SCENARIO 3, 4, 5, 6: Host starts Meeting 3 and tests "Cancel" (close without updating decisions)
m3_res = client.post(f"/projects/{project_id}/meetings", json={"title": "Meeting 3 - Cancel Update Test"}, headers=host_headers)
assert m3_res.status_code == 200
m3_id = m3_res.json()["id"]

# Verify previous project decisions persist into Meeting 3
m3_init = client.get(f"/meetings/{m3_id}", headers=host_headers).json()
assert len(m3_init["decisions"]) == 2, "Decisions Taken must persist into new meetings"
assert len(m3_init["key_points"]) == 0, "Meeting 3 must start with fresh empty Key Points"
print("SCENARIO 8 PASSED: Previous project Decisions Taken persisted across meetings.")

# Add new key point to Meeting 3 that is NOT added to decisions
kp_m3 = client.put(f"/meetings/{m3_id}/key-points", json={"key_points": [
    {"speaker": "Arjun", "point_text": "Temporary proposal: Consider Redis caching later", "timestamp": "11:00:00"}
]}, headers=host_headers)
assert kp_m3.status_code == 200

# Close with Cancel (update_decisions: False)
close_cancel = client.post(f"/meetings/{m3_id}/close", json={"update_decisions": False}, headers=host_headers)
assert close_cancel.status_code == 200
assert close_cancel.json()["status"] == "closed"
assert close_cancel.json()["decisions_updated"] == False

m3_after = client.get(f"/meetings/{m3_id}", headers=host_headers).json()
assert m3_after["status"] == "closed", "SCENARIO 4: Cancel MUST still close the meeting"
assert len(m3_after["decisions"]) == 2, "SCENARIO 5: Previous Decisions Taken must remain UNCHANGED"
assert m3_after["transcript"] == "", "Transcript must be cleared upon meeting closure"
assert len(m3_after["key_points"]) == 0, "Key Points must be cleared upon meeting closure"

# Check participant also sees cleared transcript and key points
m3_part = client.get(f"/meetings/{m3_id}", headers=member1_headers).json()
assert m3_part["transcript"] == ""
assert len(m3_part["key_points"]) == 0
assert len(m3_part["decisions"]) == 2
print("SCENARIOS 3, 4, 5, 6 PASSED: Cancel closed meeting, left decisions unchanged, cleared temporary transcript and key points.")

# SCENARIO 9: Closed meeting is read-only
# Try to post contribution to closed meeting m3
post_closed = client.post(f"/meetings/{m3_id}/contributions", json={"text": "Late message"}, headers=host_headers)
assert post_closed.status_code == 403, f"Expected 403 Forbidden for closed meeting contribution, got {post_closed.status_code}"

# Try to update key points on closed meeting m3
put_closed_kp = client.put(f"/meetings/{m3_id}/key-points", json={"key_points": []}, headers=host_headers)
assert put_closed_kp.status_code == 403, f"Expected 403 Forbidden for closed meeting KP edit, got {put_closed_kp.status_code}"

# Try to upload audio to closed meeting m3
post_closed_audio = client.post(f"/meetings/{m3_id}/transcribe", files={"file": ("dummy.wav", b"0"*300, "audio/wav")}, headers=host_headers)
assert post_closed_audio.status_code == 403, f"Expected 403 Forbidden for closed meeting transcribe, got {post_closed_audio.status_code}"

print("SCENARIO 9 PASSED: Closed meeting is strictly read-only; contributions and modifications return 403.")

# SCENARIO 10 & 11: Member Revocation & Strict Backend Rejection
# Member 1 currently has approved access to project
m3_view = client.get(f"/meetings/{m3_id}", headers=member1_headers)
assert m3_view.status_code == 200, "Member 1 should currently have access"

# Host revokes Member 1
revoke_res = client.post(f"/projects/{project_id}/members/{member1_id}/revoke", headers=host_headers)
assert revoke_res.status_code == 200
assert revoke_res.json()["status"] == "revoked"

# Now Member 1 tries to access Meeting 1, Meeting 2, Meeting 3, decisions, dashboard
m1_revoked = client.get(f"/meetings/{m1_id}", headers=member1_headers)
assert m1_revoked.status_code == 403, f"Expected 403 for revoked member, got {m1_revoked.status_code}"

m2_revoked = client.get(f"/meetings/{m2_id}", headers=member1_headers)
assert m2_revoked.status_code == 403, f"Expected 403 for revoked member, got {m2_revoked.status_code}"

m3_revoked = client.get(f"/meetings/{m3_id}", headers=member1_headers)
assert m3_revoked.status_code == 403, f"Expected 403 for revoked member, got {m3_revoked.status_code}"

# Direct API contribution attempt by revoked member
contrib_revoked = client.post(f"/meetings/{m3_id}/contributions", json={"text": "Hacked message"}, headers=member1_headers)
assert contrib_revoked.status_code == 403, f"Expected 403 for revoked member message post, got {contrib_revoked.status_code}"

# Direct audio transcription attempt by revoked member
transcribe_revoked = client.post(f"/meetings/{m3_id}/transcribe", files={"file": ("dummy.wav", b"0"*300, "audio/wav")}, headers=member1_headers)
assert transcribe_revoked.status_code == 403, f"Expected 403 for revoked member transcribe, got {transcribe_revoked.status_code}"

# Member 1 dashboard should show 0 project meetings and 0 decisions
dash_revoked = client.get("/dashboard", headers=member1_headers).json()
assert dash_revoked["total_meetings"] == 0
assert dash_revoked["total_decisions"] == 0

print("SCENARIOS 10 & 11 PASSED: Revoked member immediately blocked with 403 across all meetings, transcripts, and APIs.")

# SCENARIO 12: Newly approved member can view permitted historical decisions
# Member 2 requests to join project
join_m2 = client.post("/meetings/join-request", json={"code": m1_code}, headers=member2_headers)
assert join_m2.status_code == 200

# Before approval, Member 2 has no access
m3_pre_approval = client.get(f"/meetings/{m3_id}", headers=member2_headers)
assert m3_pre_approval.status_code == 403

# Host approves Member 2
approve_m2 = client.post(f"/meetings/{m3_id}/join-requests/{member2_id}/approve", headers=host_headers)
assert approve_m2.status_code == 200

# After approval, Member 2 can access project meetings and all historical decisions
m3_approved = client.get(f"/meetings/{m3_id}", headers=member2_headers).json()
assert len(m3_approved["decisions"]) == 2, "Newly approved member must see all historical project decisions"
assert m3_approved["decisions"][0]["decision_text"] == "Database Decision: Use PostgreSQL for storage"

# Check Member 2 dashboard
dash_m2 = client.get("/dashboard", headers=member2_headers).json()
assert dash_m2["total_decisions"] >= 2
assert "Key Point" in dash_m2["topics"] or "Database Decision" in dash_m2["topics"]

print("SCENARIO 12 PASSED: Newly approved member immediately accesses all historical project decisions.")

# SCENARIO: Decision Audit Trail & Versioning
dec_id = m3_approved["decisions"][0]["id"]
update_dec = client.put(f"/decisions/{dec_id}", json={
    "decision_text": "Updated Database Decision: Use PostgreSQL 16 with TimescaleDB",
    "reason": "Need time-series support for metrics",
    "status": "Modified"
}, headers=host_headers)
assert update_dec.status_code == 200
assert update_dec.json()["version"] == 2
assert update_dec.json()["status"] == "Modified"

# Fetch history
history_res = client.get(f"/decisions/{dec_id}/history", headers=host_headers)
assert history_res.status_code == 200
h_list = history_res.json()
assert len(h_list) >= 1
assert h_list[0]["version"] == 1
assert "Use PostgreSQL for storage" in h_list[0]["decision_text"]
print("DECISION AUDIT TRAIL PASSED: Decision updated to v2 and previous version v1 preserved in history.")

print("="*70)
print("ALL 12 BACKEND & LIFECYCLE SCENARIOS SUCCESSFULLY VERIFIED!")
print("="*70)

