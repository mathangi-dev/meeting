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
    print("=" * 70)
    print("STARTING FULL END-TO-END VERIFICATION: 404 FIX & MEETING LIFECYCLE")
    print("=" * 70)

    # 1. Register host and participant
    host_token, host_id, host_email = create_user("Alice Host", "host")
    part_token, part_id, part_email = create_user("Bob Participant", "participant")

    h_headers = {"Authorization": f"Bearer {host_token}"}
    p_headers = {"Authorization": f"Bearer {part_token}"}

    # 2. Host creates Project and Meeting 1
    create_res = client.post("/meetings", json={"title": "Project Falcon - Kickoff", "transcript": ""}, headers=h_headers)
    assert create_res.status_code == 200, f"Failed to create project meeting: {create_res.text}"
    m1 = create_res.json()
    m1_id = m1["id"]
    project_id = m1["project_id"]
    m1_code = m1["meeting_code"]
    print(f"[TEST 1] Project created: ID={project_id}, Meeting 1 ID={m1_id}, Code={m1_code}")

    # 3. Participant requests to join via code and host approves
    join_res = client.post("/meetings/join-request", json={"code": m1_code}, headers=p_headers)
    assert join_res.status_code == 200
    approve_res = client.post(f"/meetings/{m1_id}/join-requests/{part_id}/approve", headers=h_headers)
    assert approve_res.status_code == 200
    print(f"[TEST 2] Participant approved for Project ID={project_id}")

    # 4. Host and participant contribute messages to Meeting 1
    c1 = client.post(f"/meetings/{m1_id}/contributions", json={"text": "Alice: Target launch is November 15 with zero downtime."}, headers=h_headers)
    assert c1.status_code == 200
    c2 = client.post(f"/meetings/{m1_id}/contributions", json={"text": "Bob: We will deploy redundant nodes across two availability zones."}, headers=p_headers)
    assert c2.status_code == 200

    # Add key points to Meeting 1
    kp1 = client.put(f"/meetings/{m1_id}/key-points", json={"key_points": [
        {"speaker": "Alice", "point_text": "Target launch set to November 15 with zero downtime", "timestamp": "09:30:00"},
        {"speaker": "Bob", "point_text": "Deploy redundant nodes across two availability zones", "timestamp": "09:35:00"}
    ]}, headers=h_headers)
    assert kp1.status_code == 200
    print("[TEST 3] Added transcript messages and Key Points to Meeting 1")

    # 5. Check pending decisions modal check
    chk = client.post(f"/meetings/{m1_id}/check-pending-decisions", headers=h_headers)
    assert chk.status_code == 200
    assert chk.json()["has_pending"] is True
    assert len(chk.json()["pending_key_points"]) == 2
    print("[TEST 4] Pending decisions check confirmed 2 pending key points")

    # 6. Host closes Meeting 1 with Update Decisions
    close_m1 = client.post(f"/meetings/{m1_id}/close", json={"update_decisions": True}, headers=h_headers)
    assert close_m1.status_code == 200
    assert close_m1.json()["status"] == "closed"
    assert close_m1.json()["decisions_added"] == 2
    print("[TEST 5] Meeting 1 closed with update_decisions=True; 2 decisions added")

    # 7. Verify Meeting 1 is closed and temporary content is cleared
    # A) Host perspective
    m1_host_view = client.get(f"/meetings/{m1_id}", headers=h_headers).json()
    assert m1_host_view["status"] == "closed"
    assert m1_host_view["transcript"] == "", "Meeting 1 transcript must be cleared"
    assert len(m1_host_view["key_points"]) == 0, "Meeting 1 key points must be cleared"
    assert len(m1_host_view["decisions"]) == 2, "Meeting 1 decisions must be preserved"

    # B) Participant perspective (direct API request)
    m1_part_view = client.get(f"/meetings/{m1_id}", headers=p_headers).json()
    assert m1_part_view["status"] == "closed"
    assert m1_part_view["transcript"] == "", "Participant must not see cleared transcript"
    assert len(m1_part_view["key_points"]) == 0, "Participant must not see cleared key points"
    assert len(m1_part_view["decisions"]) == 2, "Participant must see preserved project decisions"

    # C) Closed meeting rejects contributions and edits
    post_closed = client.post(f"/meetings/{m1_id}/contributions", json={"text": "Late message"}, headers=p_headers)
    assert post_closed.status_code == 403, f"Expected 403, got {post_closed.status_code}"
    edit_closed = client.put(f"/meetings/{m1_id}/key-points", json={"key_points": []}, headers=h_headers)
    assert edit_closed.status_code == 403, f"Expected 403, got {edit_closed.status_code}"
    print("[TEST 6] Meeting 1 transcript & key points verified cleared and protected (403 for mutations)")

    # 8. Host clicks "Start New Meeting in Project" -> calls POST /projects/{project_id}/meetings
    # This was the 404 endpoint in Vite!
    m2_res = client.post(f"/projects/{project_id}/meetings", json={"title": "Project Falcon - Architecture Review"}, headers=h_headers)
    assert m2_res.status_code == 200, f"Expected 200, got {m2_res.status_code}: {m2_res.text}"
    m2 = m2_res.json()
    m2_id = m2["id"]
    m2_code = m2["meeting_code"]
    assert m2_id != m1_id, "New meeting must have a new unique ID"
    print(f"[TEST 7] Successfully created Meeting 2 (ID={m2_id}, code={m2_code}) without 404 error!")

    # 9. Verify Meeting 2 starts completely fresh with preserved decisions
    # A) Host perspective
    m2_host_view = client.get(f"/meetings/{m2_id}", headers=h_headers).json()
    assert m2_host_view["status"] == "active"
    assert m2_host_view["transcript"] == "", "Meeting 2 must start with empty transcript"
    assert len(m2_host_view["key_points"]) == 0, "Meeting 2 must start with empty Key Points"
    assert len(m2_host_view["decisions"]) == 2, "Meeting 2 must preserve existing Decisions Taken"

    # B) Participant perspective (approved project member automatically has access)
    m2_part_view = client.get(f"/meetings/{m2_id}", headers=p_headers).json()
    assert m2_part_view["status"] == "active"
    assert m2_part_view["transcript"] == ""
    assert len(m2_part_view["key_points"]) == 0
    assert len(m2_part_view["decisions"]) == 2
    print("[TEST 8] Meeting 2 verified starting completely fresh (empty transcript, empty KP, 2 preserved decisions)")

    # 10. Test Cancel flow on Meeting 2: Add KP, close with update_decisions=False
    c3 = client.post(f"/meetings/{m2_id}/contributions", json={"text": "Alice: Suggesting MongoDB for telemetry."}, headers=h_headers)
    assert c3.status_code == 200
    kp2 = client.put(f"/meetings/{m2_id}/key-points", json={"key_points": [
        {"speaker": "Alice", "point_text": "Suggesting MongoDB for telemetry", "timestamp": "11:00:00"}
    ]}, headers=h_headers)
    assert kp2.status_code == 200

    close_m2 = client.post(f"/meetings/{m2_id}/close", json={"update_decisions": False}, headers=h_headers)
    assert close_m2.status_code == 200
    assert close_m2.json()["status"] == "closed"
    assert close_m2.json()["decisions_updated"] is False

    m2_after = client.get(f"/meetings/{m2_id}", headers=h_headers).json()
    assert m2_after["status"] == "closed"
    assert len(m2_after["decisions"]) == 2, "Decisions Taken must remain unchanged when Cancel is clicked"
    assert m2_after["transcript"] == "", "Meeting 2 transcript cleared on closure"
    assert len(m2_after["key_points"]) == 0, "Meeting 2 key points cleared on closure"
    print("[TEST 9] Cancel flow verified: meeting closed, decisions unchanged (2), transcript & KP cleared")

    # 11. Test alternate creation route POST /meetings with project_id
    m3_res = client.post("/meetings", json={"title": "Project Falcon - Sprint 3", "project_id": project_id, "transcript": ""}, headers=h_headers)
    assert m3_res.status_code == 200
    m3 = m3_res.json()
    m3_id = m3["id"]
    assert m3_id != m2_id and m3_id != m1_id
    m3_view = client.get(f"/meetings/{m3_id}", headers=h_headers).json()
    assert m3_view["status"] == "active"
    assert m3_view["transcript"] == ""
    assert len(m3_view["key_points"]) == 0
    assert len(m3_view["decisions"]) == 2
    print(f"[TEST 10] Alternative route POST /meetings with project_id={project_id} verified (Meeting ID={m3_id})")

    print("=" * 70)
    print("ALL 10 END-TO-END TESTS PASSED PERFECTLY!")
    print("=" * 70)

if __name__ == "__main__":
    run_tests()

