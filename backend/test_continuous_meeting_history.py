import os
import sys
from fastapi.testclient import TestClient
import main
import models
from database import SessionLocal

client = TestClient(main.app)

def create_user(name, prefix):
    unique = os.urandom(4).hex()
    email = f"{prefix}_{unique}@example.com"
    pwd = "Password123!"
    r = client.post("/auth/register", json={"name": name, "email": email, "password": pwd})
    assert r.status_code == 200, f"Register failed: {r.text}"
    token = r.json()["access_token"]
    user_id = r.json()["user"]["id"]
    return token, user_id, email

def run_tests():
    print("=" * 75)
    print("STARTING 14-STEP VERIFICATION: CONTINUOUS PROJECT MEETING HISTORY & GROUPED DECISIONS")
    print("=" * 75)

    db = SessionLocal()

    # Create host and member
    host_token, host_id, host_email = create_user("Alice Host", "host")
    member_token, member_id, member_email = create_user("Bob Member", "member")
    h_headers = {"Authorization": f"Bearer {host_token}"}
    m_headers = {"Authorization": f"Bearer {member_token}"}

    # STEP 1 & 2: Create Project 5 and Meeting 1 with a name
    create_res = client.post("/meetings", json={"title": "Project 5", "transcript": ""}, headers=h_headers)
    assert create_res.status_code == 200, f"Failed create: {create_res.text}"
    m1_card = create_res.json()
    project_id = m1_card["project_id"]
    m1_id = m1_card["id"]
    p_code = m1_card["meeting_code"]
    print(f"[STEP 1 & 2 PASSED] Created Project 5 (ID={project_id}) with Meeting 1 (ID={m1_id}, code={p_code})")

    # Member joins Project 5
    join_res = client.post("/meetings/join-request", json={"code": p_code}, headers=m_headers)
    assert join_res.status_code == 200
    app_res = client.post(f"/meetings/{m1_id}/join-requests/{member_id}/approve", headers=h_headers)
    assert app_res.status_code == 200
    print(f"[MEMBERSHIP] Member Bob joined and was approved for Project 5.")

    # STEP 3: Add and confirm two decisions in Meeting 1
    c1 = client.post(f"/meetings/{m1_id}/contributions", json={"text": "Alice: Decision: We adopt Postgres 16 for primary data storage."}, headers=h_headers)
    assert c1.status_code == 200
    c2 = client.post(f"/meetings/{m1_id}/contributions", json={"text": "Bob: Decision: Docker Compose will be standard for local environments."}, headers=m_headers)
    assert c2.status_code == 200

    kp1 = client.put(f"/meetings/{m1_id}/key-points", json={"key_points": [
        {"speaker": "Alice", "point_text": "Adopt Postgres 16 for primary data storage", "timestamp": "10:00:00"},
        {"speaker": "Bob", "point_text": "Docker Compose is standard for local environments", "timestamp": "10:05:00"}
    ]}, headers=h_headers)
    assert kp1.status_code == 200

    # STEP 4: End Meeting 1 and confirm decisions
    close_m1 = client.post(f"/meetings/{m1_id}/close", json={"update_decisions": True}, headers=h_headers)
    assert close_m1.status_code == 200
    assert close_m1.json()["decisions_added"] == 2

    m1_view = client.get(f"/meetings/{m1_id}", headers=h_headers).json()
    assert m1_view["status"] == "closed"
    assert m1_view["transcript"] == "", "Meeting 1 transcript must be cleared on end"
    assert len(m1_view["key_points"]) == 0, "Meeting 1 key points must be cleared on end"
    assert len(m1_view["decisions"]) == 2, "Meeting 1 confirmed decisions must be preserved"
    assert m1_view["session_number"] == 1
    print(f"[STEP 3 & 4 PASSED] Meeting 1 ended, transcript/KP cleared, 2 decisions confirmed and preserved.")

    # STEP 5: Start Meeting 2 inside the same project
    m2_res = client.post(f"/projects/{project_id}/meetings", json={"title": "Sprint 2 Planning"}, headers=h_headers)
    assert m2_res.status_code == 200
    m2_card = m2_res.json()
    m2_id = m2_card["id"]
    assert m2_id != m1_id, "Meeting 2 must have distinct session ID"
    assert m2_card["session_number"] == 2, f"Expected session_number 2, got {m2_card['session_number']}"
    print(f"[STEP 5 PASSED] Started Meeting 2 (ID={m2_id}, session_number={m2_card['session_number']}, title='{m2_card['session_title']}') inside Project 5.")

    # STEP 6: Confirm Meeting 2 transcript and Key Points are empty
    m2_view = client.get(f"/meetings/{m2_id}", headers=h_headers).json()
    assert m2_view["transcript"] == "", "Meeting 2 transcript must start empty"
    assert len(m2_view["key_points"]) == 0, "Meeting 2 key points must start empty"
    assert m2_view["status"] == "active"
    print(f"[STEP 6 PASSED] Meeting 2 verified starting fresh with empty transcript and Key Points.")

    # STEP 7: Confirm Meeting 1 decisions are still visible in Meeting 2
    assert len(m2_view["decisions"]) == 2, f"Expected 2 preserved decisions, got {len(m2_view['decisions'])}"
    print(f"[STEP 7 PASSED] Meeting 1 decisions ({len(m2_view['decisions'])}) remain preserved and visible in Meeting 2.")

    # STEP 8: Add two new decisions in Meeting 2
    kp2 = client.put(f"/meetings/{m2_id}/key-points", json={"key_points": [
        {"speaker": "Alice", "point_text": "Architecture Decision: Redis cache layer for session auth", "timestamp": "11:00:00"},
        {"speaker": "Bob", "point_text": "Security Decision: OAuth2 JWT tokens with 15min expiry", "timestamp": "11:15:00"}
    ]}, headers=h_headers)
    assert kp2.status_code == 200

    # STEP 9: End Meeting 2 and confirm decisions
    close_m2 = client.post(f"/meetings/{m2_id}/close", json={"update_decisions": True}, headers=h_headers)
    assert close_m2.status_code == 200
    assert close_m2.json()["decisions_added"] == 2
    print(f"[STEP 8 & 9 PASSED] Meeting 2 confirmed 2 new decisions and closed successfully.")

    # STEP 10: Start Meeting 3 inside the same project
    m3_res = client.post(f"/projects/{project_id}/meetings", json={"title": "Architecture Review"}, headers=h_headers)
    assert m3_res.status_code == 200
    m3_card = m3_res.json()
    m3_id = m3_card["id"]
    assert m3_card["session_number"] == 3, f"Expected session_number 3, got {m3_card['session_number']}"
    print(f"[STEP 10 PASSED] Started Meeting 3 (ID={m3_id}, session_number={m3_card['session_number']}, title='{m3_card['session_title']}') inside Project 5.")

    # STEP 11: Confirm all previous decisions are grouped correctly under Meeting 1 and Meeting 2
    m3_view = client.get(f"/meetings/{m3_id}", headers=h_headers).json()
    assert len(m3_view["decisions"]) == 4, f"Expected 4 total project decisions, got {len(m3_view['decisions'])}"

    # Check decisions_by_meeting
    groups = m3_view.get("decisions_by_meeting", [])
    assert len(groups) == 3, f"Expected 3 meeting session groups, got {len(groups)}"

    g1 = groups[0]
    assert g1["session_number"] == 1
    assert "Project 5" in g1["session_title"]
    assert len(g1["decisions"]) == 2, f"Meeting 1 should have 2 decisions, got {len(g1['decisions'])}"
    assert "Postgres 16" in g1["decisions"][0]["decision_text"]

    g2 = groups[1]
    assert g2["session_number"] == 2
    assert "Sprint 2 Planning" in g2["session_title"]
    assert len(g2["decisions"]) == 2, f"Meeting 2 should have 2 decisions, got {len(g2['decisions'])}"
    assert "Redis cache" in g2["decisions"][0]["decision_text"]

    g3 = groups[2]
    assert g3["session_number"] == 3
    assert "Architecture Review" in g3["session_title"]
    assert len(g3["decisions"]) == 0, f"Meeting 3 should have 0 decisions initially, got {len(g3['decisions'])}"
    assert g3["session_status"] == "active"
    print(f"[STEP 11 PASSED] Confirmed decisions are grouped correctly under Meeting 1 (2), Meeting 2 (2), and Meeting 3 (0).")

    # STEP 12: Confirm Meeting 3 starts fresh
    assert m3_view["transcript"] == "", "Meeting 3 transcript must start fresh"
    assert len(m3_view["key_points"]) == 0, "Meeting 3 Key Points must start fresh"
    assert m3_view["status"] == "active"
    print(f"[STEP 12 PASSED] Meeting 3 verified starting completely fresh.")

    # STEP 13: Confirm project members and permissions remain consistent
    # Bob (member) fetches Meeting 3
    bob_m3 = client.get(f"/meetings/{m3_id}", headers=m_headers).json()
    assert len(bob_m3["decisions"]) == 4, "Member must see all 4 project decisions"
    assert len(bob_m3["decisions_by_meeting"]) == 3, "Member must see all 3 session groups"

    # Bob can also view closed Meeting 1 and Meeting 2 historical records
    bob_m1 = client.get(f"/meetings/{m1_id}", headers=m_headers).json()
    assert bob_m1["status"] == "closed"
    assert bob_m1["transcript"] == "", "Bob cannot view cleared transcript"
    bob_m2 = client.get(f"/meetings/{m2_id}", headers=m_headers).json()
    assert bob_m2["status"] == "closed"

    # Test member revocation: Create charlie, request, approve, then revoke
    charlie_token, charlie_id, _ = create_user("Charlie", "charlie")
    # Charlie requests join
    client.post("/meetings/join-request", json={"code": p_code}, headers={"Authorization": f"Bearer {charlie_token}"})
    # Host approves charlie
    client.post(f"/meetings/{m3_id}/join-requests/{charlie_id}/approve", headers=h_headers)
    # Host revokes charlie
    rev_res = client.post(f"/projects/{project_id}/members/{charlie_id}/revoke", headers=h_headers)
    assert rev_res.status_code == 200

    # Charlie blocked from all project meetings
    for mid in [m1_id, m2_id, m3_id]:
        chk_rev = client.get(f"/meetings/{mid}", headers={"Authorization": f"Bearer {charlie_token}"})
        # If not approved or revoked, returns 403
        assert chk_rev.status_code == 403
    print(f"[STEP 13 PASSED] Project members and permissions verified consistent across all sessions.")

    # STEP 14: Confirm no duplicate project or membership records created
    # Query database directly
    proj_rows = db.query(models.Project).filter_by(id=project_id).all()
    assert len(proj_rows) == 1, f"Expected exactly 1 Project record, got {len(proj_rows)}"

    host_memberships = db.query(models.ProjectMembership).filter_by(project_id=project_id, user_id=host_id).all()
    assert len(host_memberships) == 1, f"Expected exactly 1 host ProjectMembership, got {len(host_memberships)}"

    bob_memberships = db.query(models.ProjectMembership).filter_by(project_id=project_id, user_id=member_id).all()
    assert len(bob_memberships) == 1, f"Expected exactly 1 member ProjectMembership, got {len(bob_memberships)}"

    meeting_rows = db.query(models.Meeting).filter_by(project_id=project_id).order_by(models.Meeting.session_number.asc()).all()
    assert len(meeting_rows) == 3, f"Expected 3 meeting session records, got {len(meeting_rows)}"
    assert [m.session_number for m in meeting_rows] == [1, 2, 3], f"Sequence numbers mismatch: {[m.session_number for m in meeting_rows]}"

    # Continuous Project Workspace check in list_meetings:
    # GET /meetings should return ONE card for Project 5, pointing to current active Meeting 3
    list_res = client.get("/meetings", headers=h_headers).json()
    proj_cards = [c for c in list_res if c.get("project_id") == project_id]
    assert len(proj_cards) == 1, f"GET /meetings should return exactly ONE workspace card for Project 5, got {len(proj_cards)}"
    assert proj_cards[0]["id"] == m3_id, "Project workspace card should point to active Meeting 3"
    assert proj_cards[0]["session_number"] == 3
    assert proj_cards[0]["session_count"] == 3
    assert proj_cards[0]["decision_count"] == 4
    print(f"[STEP 14 PASSED] Verified database efficiency: exactly 1 Project, 1 host membership, 1 member membership, 3 sessions [1, 2, 3], and 1 continuous workspace in /meetings.")

    db.close()
    print("=" * 75)
    print("ALL 14 STEPS PASSED PERFECTLY!")
    print("=" * 75)

if __name__ == "__main__":
    run_tests()
