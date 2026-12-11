import os
import sys
from fastapi.testclient import TestClient

# Ensure backend directory is in python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import main
import models
from database import SessionLocal
from analysis import (
    analyze_contextual_meeting_intelligence,
    normalize_transcript,
)

client = TestClient(main.app)

def create_user(name: str, prefix: str):
    unique = os.urandom(4).hex()
    email = f"{prefix}_{unique}@example.com"
    pwd = "Password123!"
    r = client.post("/auth/register", json={"name": name, "email": email, "password": pwd})
    assert r.status_code == 200, f"Register failed: {r.text}"
    token = r.json()["access_token"]
    user_id = r.json()["user"]["id"]
    return token, user_id, email

def run_contextual_intelligence_tests():
    print("=" * 80)
    print("STARTING 10-SCENARIO VERIFICATION: CONTEXTUAL MEETING INTELLIGENCE")
    print("=" * 80)

    host_token, host_id, _ = create_user("Alice Host", "host")
    hp_token, hp_id, _ = create_user("HP", "hp")
    hary_token, hary_id, _ = create_user("Hary", "hary")

    h_headers = {"Authorization": f"Bearer {host_token}"}
    hp_headers = {"Authorization": f"Bearer {hp_token}"}
    hary_headers = {"Authorization": f"Bearer {hary_token}"}

    # Create Project Workspace
    res = client.post("/meetings", json={"title": "Contextual Intelligence Project", "transcript": ""}, headers=h_headers)
    assert res.status_code == 200, res.text
    m1_card = res.json()
    project_id = m1_card["project_id"]
    m1_id = m1_card["id"]
    meeting_code = m1_card["meeting_code"]

    # Approve HP and Hary
    client.post("/meetings/join-request", json={"code": meeting_code}, headers=hp_headers)
    client.post("/meetings/join-request", json={"code": meeting_code}, headers=hary_headers)
    client.post(f"/meetings/{m1_id}/join-requests/{hp_id}/approve", headers=h_headers)
    client.post(f"/meetings/{m1_id}/join-requests/{hary_id}/approve", headers=h_headers)

    # -------------------------------------------------------------------------
    # SCENARIO 1: Confirmed Decision (Clear Consensus & Host Confirmation)
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 1: Confirmed Decision ---")
    s1_transcript = (
        "[10:00:00] Host: Should we use PostgreSQL for the primary database?\n"
        "[10:00:15] HP: Yes, PostgreSQL handles our JSON data and ACID transactions well.\n"
        "[10:00:30] Hary: I agree, PostgreSQL is the right choice.\n"
        "[10:00:45] Host: Great, it is confirmed and agreed: we will use PostgreSQL as our database."
    )
    res_s1 = analyze_contextual_meeting_intelligence(s1_transcript)
    decisions_s1 = res_s1["decisions"]
    confirmed_decs = [d for d in decisions_s1 if d["status"] == "Confirmed"]
    assert len(confirmed_decs) >= 1, f"Expected confirmed decision, got: {decisions_s1}"
    assert "postgresql" in confirmed_decs[0]["decision_text"].lower()
    assert confirmed_decs[0]["is_confirmed"] is True
    print(f"[SCENARIO 1 PASSED] Confirmed decision detected: '{confirmed_decs[0]['decision_text']}' (status={confirmed_decs[0]['status']})")

    # -------------------------------------------------------------------------
    # SCENARIO 2: Rejected Suggestion (Suggestion rejected by team/host)
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 2: Rejected Suggestion ---")
    s2_transcript = (
        "[10:05:00] HP: I suggest we use Redis as our primary database for all user data.\n"
        "[10:05:20] Hary: No, Redis is an in-memory cache and won't work as a primary persistent store.\n"
        "[10:05:40] Host: I agree with Hary, let's reject the proposal to use Redis as the primary database."
    )
    res_s2 = analyze_contextual_meeting_intelligence(s2_transcript)
    decisions_s2 = res_s2["decisions"]
    rejected_decs = [d for d in decisions_s2 if d["status"] == "Rejected"]
    assert len(rejected_decs) >= 1, f"Expected rejected suggestion, got: {decisions_s2}"
    assert "redis" in rejected_decs[0]["decision_text"].lower()
    assert rejected_decs[0]["is_confirmed"] is False
    print(f"[SCENARIO 2 PASSED] Rejected suggestion detected: '{rejected_decs[0]['decision_text']}' (status={rejected_decs[0]['status']}, is_confirmed={rejected_decs[0]['is_confirmed']})")

    # -------------------------------------------------------------------------
    # SCENARIO 3: Disagreement / Conflict Alert
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 3: Disagreement ---")
    s3_transcript = (
        "[10:10:00] HP: We should deploy our infrastructure on Google Cloud Platform (GCP).\n"
        "[10:10:25] Hary: I strongly disagree, AWS has much better tooling for our current stack and I oppose using GCP.\n"
        "[10:10:45] Host: We don't have consensus yet, so let's keep this open for now."
    )
    res_s3 = analyze_contextual_meeting_intelligence(s3_transcript)
    conflicts_s3 = res_s3["unresolved_discussions"]
    disagreements = [c for c in conflicts_s3 if c["conflict_type"] == "Disagreement"]
    assert len(disagreements) >= 1, f"Expected disagreement conflict, got: {conflicts_s3}"
    assert disagreements[0]["speaker_a"].lower() in ("hp", "hary")
    assert disagreements[0]["speaker_b"].lower() in ("hp", "hary")
    assert disagreements[0]["status"] == "Unresolved"
    print(f"[SCENARIO 3 PASSED] Disagreement detected between {disagreements[0]['speaker_a']} and {disagreements[0]['speaker_b']}: {disagreements[0]['summary']}")

    # -------------------------------------------------------------------------
    # SCENARIO 4: Clear Deadline Task ("Finish by Wednesday")
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 4: Clear Deadline Task ---")
    s4_transcript = (
        "[10:15:00] Hary: I will finish the API authentication endpoints by Wednesday."
    )
    res_s4 = analyze_contextual_meeting_intelligence(s4_transcript)
    actions_s4 = res_s4["action_items"]
    assert len(actions_s4) >= 1, f"Expected action item, got: {actions_s4}"
    assert actions_s4[0]["owner"] == "Hary"
    assert actions_s4[0]["deadline"] == "Wednesday"
    print(f"[SCENARIO 4 PASSED] Action item: '{actions_s4[0]['task_description']}', Owner={actions_s4[0]['owner']}, Deadline={actions_s4[0]['deadline']}")

    # -------------------------------------------------------------------------
    # SCENARIO 5: Unclear Deadline Task ("soon" / missing deadline)
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 5: Unclear Deadline Task ---")
    s5_transcript = (
        "[10:20:00] HP: We need to write comprehensive unit tests soon."
    )
    res_s5 = analyze_contextual_meeting_intelligence(s5_transcript)
    actions_s5 = res_s5["action_items"]
    assert len(actions_s5) >= 1, f"Expected action item, got: {actions_s5}"
    assert actions_s5[0]["owner"] == "Unassigned"
    assert actions_s5[0]["deadline"] == "Unspecified"
    print(f"[SCENARIO 5 PASSED] Unclear task: '{actions_s5[0]['task_description']}', Owner={actions_s5[0]['owner']}, Deadline={actions_s5[0]['deadline']}")

    # -------------------------------------------------------------------------
    # SCENARIO 6: Assigned Person ("Hary will lead...")
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 6: Assigned Person ---")
    s6_transcript = (
        "[10:25:00] Host: Hary will lead the frontend architecture and design system."
    )
    res_s6 = analyze_contextual_meeting_intelligence(s6_transcript)
    actions_s6 = res_s6["action_items"]
    assert len(actions_s6) >= 1, f"Expected action item, got: {actions_s6}"
    assert actions_s6[0]["owner"] == "Hary"
    print(f"[SCENARIO 6 PASSED] Assigned task: '{actions_s6[0]['task_description']}', Owner={actions_s6[0]['owner']}")

    # -------------------------------------------------------------------------
    # SCENARIO 7: Modified Decision in Later Meeting (MySQL -> PostgreSQL)
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 7: Modified Decision in Later Meeting ---")
    past_memory = {
        "past_decisions": [
            {
                "id": 101,
                "topic": "Database Technology",
                "decision_text": "Use MySQL database",
                "status": "Active",
                "version": 1,
                "original_meeting_session_number": 1,
            }
        ]
    }
    s7_transcript = (
        "[11:00:00] Host: In Meeting 1 we decided to use MySQL. However, MySQL queries were too slow during testing.\n"
        "[11:00:20] HP: Yes, we need to migrate to PostgreSQL for better performance.\n"
        "[11:00:40] Host: Agreed, we modify our decision: we will replace MySQL with PostgreSQL."
    )
    res_s7 = analyze_contextual_meeting_intelligence(s7_transcript, project_memory=past_memory)
    changes_s7 = res_s7["decision_changes"]
    mod_changes = [c for c in changes_s7 if c["change_type"] == "Modified"]
    assert len(mod_changes) >= 1, f"Expected modified decision change, got: {changes_s7}"
    assert "mysql" in mod_changes[0]["old_decision_text"].lower()
    assert "postgresql" in mod_changes[0]["new_decision_text"].lower()
    print(f"[SCENARIO 7 PASSED] Decision change detected: Type={mod_changes[0]['change_type']}, Old='{mod_changes[0]['old_decision_text']}', New='{mod_changes[0]['new_decision_text']}'")

    # -------------------------------------------------------------------------
    # SCENARIO 8: Unchanged Decision Confirmed in Later Meeting
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 8: Unchanged Decision ---")
    past_memory_s8 = {
        "past_decisions": [
            {
                "id": 102,
                "topic": "Frontend Framework",
                "decision_text": "Use React Native for mobile app",
                "status": "Active",
                "version": 1,
                "original_meeting_session_number": 1,
            }
        ]
    }
    s8_transcript = (
        "[11:10:00] HP: Should we reconsider our frontend framework?\n"
        "[11:10:20] Host: No, our frontend framework decision remains unchanged; we are sticking with React Native as decided in Meeting 1."
    )
    res_s8 = analyze_contextual_meeting_intelligence(s8_transcript, project_memory=past_memory_s8)
    changes_s8 = res_s8["decision_changes"]
    unchanged = [c for c in changes_s8 if c["change_type"] == "Unchanged"]
    assert len(unchanged) >= 1, f"Expected unchanged decision change, got: {changes_s8}"
    assert unchanged[0]["topic"] == "Frontend Framework"
    assert "react native" in unchanged[0]["new_decision_text"].lower()
    print(f"[SCENARIO 8 PASSED] Unchanged decision confirmed: Topic='{unchanged[0]['topic']}', ChangeType={unchanged[0]['change_type']}")

    # -------------------------------------------------------------------------
    # SCENARIO 9: Unresolved Discussion (Open Question Tabled)
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 9: Unresolved Discussion ---")
    s9_transcript = (
        "[11:20:00] HP: How should we handle payment gateway integrations? Stripe or PayPal?\n"
        "[11:20:20] Hary: We haven't researched their fee structures yet.\n"
        "[11:20:40] Host: That's an open question. Let's table payment integration for our next meeting without deciding today."
    )
    res_s9 = analyze_contextual_meeting_intelligence(s9_transcript)
    conflicts_s9 = res_s9["unresolved_discussions"]
    open_questions = [c for c in conflicts_s9 if c["conflict_type"] == "Open Question"]
    assert len(open_questions) >= 1, f"Expected open question conflict, got: {conflicts_s9}"
    assert open_questions[0]["status"] == "Unresolved"
    print(f"[SCENARIO 9 PASSED] Open question detected: Topic='{open_questions[0]['topic']}', Type={open_questions[0]['conflict_type']}, Status={open_questions[0]['status']}")

    # -------------------------------------------------------------------------
    # SCENARIO 10: Dependent Tasks
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 10: Dependent Tasks ---")
    s10_transcript = (
        "[11:30:00] Hary: I will finish creating the database models by Wednesday.\n"
        "[11:30:25] HP: I will implement the user authentication APIs once the database models are complete."
    )
    res_s10 = analyze_contextual_meeting_intelligence(s10_transcript)
    actions_s10 = res_s10["action_items"]
    assert len(actions_s10) >= 2, f"Expected 2 action items, got: {actions_s10}"
    dep_action = [a for a in actions_s10 if a["dependency"] is not None]
    assert len(dep_action) >= 1, f"Expected dependent task, got: {actions_s10}"
    assert "database models" in dep_action[0]["dependency"].lower()
    assert dep_action[0]["owner"] == "HP"
    print(f"[SCENARIO 10 PASSED] Dependent task: '{dep_action[0]['task_description']}', Owner={dep_action[0]['owner']}, Dependency='{dep_action[0]['dependency']}'")

    # -------------------------------------------------------------------------
    # END-TO-END WORKSPACE INTEGRATION VERIFICATION
    # -------------------------------------------------------------------------
    print("\n--- END-TO-END WORKSPACE INTEGRATION VERIFICATION ---")
    # Feed composite conversation to Meeting 1
    full_m1 = (
        s1_transcript + "\n" +
        s2_transcript + "\n" +
        s3_transcript + "\n" +
        s4_transcript + "\n" +
        s5_transcript + "\n" +
        s10_transcript
    )
    contrib_res = client.post(f"/meetings/{m1_id}/contributions", json={"text": full_m1}, headers=h_headers)
    assert contrib_res.status_code == 200, contrib_res.text

    # Verify Meeting 1 details contain action items and unresolved discussions
    m1_detail = client.get(f"/meetings/{m1_id}", headers=h_headers).json()
    assert len(m1_detail["action_items"]) >= 3, f"Expected >=3 action items, got {len(m1_detail['action_items'])}"
    assert len(m1_detail["unresolved_discussions"]) >= 1, f"Expected >=1 unresolved discussion, got {len(m1_detail['unresolved_discussions'])}"
    print(f"[E2E PASSED] Meeting 1 details include {len(m1_detail['action_items'])} action items and {len(m1_detail['unresolved_discussions'])} unresolved discussions.")

    # Close Meeting 1 with update_decisions=True
    close_res = client.post(f"/meetings/{m1_id}/close", json={"update_decisions": True}, headers=h_headers)
    assert close_res.status_code == 200, close_res.text

    # Verify Meeting 1 decisions taken:
    # 1. Confirmed PostgreSQL decision IS in Decisions Taken
    # 2. Rejected Redis decision is NOT in Decisions Taken
    m1_after = client.get(f"/meetings/{m1_id}", headers=h_headers).json()
    all_dec_texts = " ".join(d["decision_text"].lower() for d in m1_after["decisions"])
    assert "postgresql" in all_dec_texts, "PostgreSQL should be in Decisions Taken"
    assert "redis" not in all_dec_texts, "Rejected Redis decision must NOT be in Decisions Taken"
    print(f"[E2E PASSED] Confirmed decision (PostgreSQL) is in Decisions Taken, Rejected suggestion (Redis) is NOT in Decisions Taken.")

    # Start Meeting 2 in same project
    m2_res = client.post(f"/projects/{project_id}/meetings", json={"title": "Sprint 2 Architecture"}, headers=h_headers)
    assert m2_res.status_code == 200, m2_res.text
    m2_id = m2_res.json()["id"]

    # Verify Meeting 2 has access to project action items and unresolved discussions
    m2_detail = client.get(f"/meetings/{m2_id}", headers=h_headers).json()
    assert len(m2_detail["action_items"]) >= 3, "Action items should persist across sessions at project level"
    assert len(m2_detail["unresolved_discussions"]) >= 1, "Unresolved discussions should persist across sessions"
    assert len(m2_detail["decisions"]) >= 1, "Decisions Taken should persist across sessions"
    print(f"[E2E PASSED] Meeting 2 started fresh with {len(m2_detail['decisions'])} preserved decisions, {len(m2_detail['action_items'])} pending action items, and {len(m2_detail['unresolved_discussions'])} unresolved discussions.")

    # Test Action Item Status Update endpoint
    test_ai_id = m2_detail["action_items"][0]["id"]
    put_ai = client.put(f"/action-items/{test_ai_id}", json={"status": "In Progress", "owner": "Hary"}, headers=h_headers)
    assert put_ai.status_code == 200
    assert put_ai.json()["status"] == "In Progress"
    print(f"[E2E PASSED] Action item {test_ai_id} updated to 'In Progress'.")

    # Test Unresolved Discussion Status Update endpoint
    test_ud_id = m2_detail["unresolved_discussions"][0]["id"]
    put_ud = client.put(f"/unresolved-discussions/{test_ud_id}", json={"status": "In Discussion", "resolution_suggestion": "Team meeting on Friday"}, headers=h_headers)
    assert put_ud.status_code == 200
    assert put_ud.json()["status"] == "In Discussion"
    print(f"[E2E PASSED] Unresolved discussion {test_ud_id} updated to 'In Discussion'.")

    print("\n" + "=" * 80)
    print("ALL 10 CONTEXTUAL INTELLIGENCE SCENARIOS + E2E TESTS PASSED PERFECTLY!")
    print("=" * 80)

if __name__ == "__main__":
    run_contextual_intelligence_tests()

