"""
Test Suite: Universal Meeting Discourse Understanding & General Key Points Synthesis

Verifies:
1. The AI understands complete conversations with multi-speaker context.
2. Connects statements across speakers (Proposals, Modifications, Agreements, Decisions).
3. Synthesizes multi-speaker threads into unified points in its own words.
4. Identifies important meeting elements topic-agnostically (no hardcoded keywords):
   - Completed work and progress updates
   - Problems, bottlenecks, and risks
   - Proposed ideas, solutions, and design choices
   - Confirmed decisions and consensus
   - Tasks, responsibilities, assignees, deadlines, and time constraints
   - Future plans and scheduled events
5. Generalizes across 5 diverse domains:
   - Healthcare / Emergency Clinic Operations
   - Construction / Civil Engineering Logistics
   - Brand Marketing Campaign Strategy
   - Legal & Regulatory Compliance Audit
   - Software / IT Platform Development
6. Preserves critical entity metrics, dates, and names.
7. Filters out greetings, audio checks, and chit-chat.
8. Verifies end-to-end integration via FastAPI HTTP API.
"""
import os
import sys

# Ensure backend directory is in path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi.testclient import TestClient
import main
import models
from database import SessionLocal
from analysis import (
    summarize_full_transcript_key_points,
    _extract_local_fallback_key_points,
    normalize_transcript,
    check_transcript_sufficiency,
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

def run_tests():
    print("=" * 80)
    print("STARTING UNIVERSAL CONVERSATION DISCOURSE & KEY POINTS TEST SUITE")
    print("=" * 80)

    # =========================================================================
    # TEST 1: Healthcare / Emergency Clinic Operations
    # =========================================================================
    print("\n--- TEST 1: Healthcare / Emergency Clinic Operations ---")
    hc_transcript = (
        "[09:00:10] Dr. Adams: Good morning team. We need to resolve the triage bottleneck in our emergency department. Patients are waiting over 75 minutes during peak evening hours.\n"
        "[09:00:35] Nurse Sarah: I suggest we implement a fast-track triage protocol for low-acuity cases to reduce wait times.\n"
        "[09:00:55] Dr. Adams: That's a great approach. Agreed, let's adopt the fast-track triage protocol starting next Monday.\n"
        "[09:01:15] Nurse Sarah: I'll conduct the fast-track training sessions for all shifts by Thursday afternoon."
    )
    res_hc = summarize_full_transcript_key_points(hc_transcript, force=True)
    kps_hc = res_hc["key_points"]
    assert len(kps_hc) >= 2, f"Expected at least 2 key points, got {len(kps_hc)}: {kps_hc}"

    # Check that Nurse Sarah & Dr. Adams agreement is synthesized
    agree_found = any("fast-track triage protocol" in p["point"].lower() and "agreed" in p["point"].lower() for p in kps_hc)
    assert agree_found, f"Expected agreement on fast-track triage protocol, got: {kps_hc}"

    # Check Nurse Sarah's commitment with deadline is captured
    commit_found = any("training" in p["point"].lower() and "thursday" in p["point"].lower() for p in kps_hc)
    assert commit_found, f"Expected Nurse Sarah commitment with Thursday deadline, got: {kps_hc}"
    print(f"[TEST 1 PASSED] Healthcare points extracted ({len(kps_hc)} points):")
    for kp in kps_hc:
        print(f"  - [{kp.get('timestamp') or 'N/A'}] {kp['speaker']}: {kp['point']}")

    # =========================================================================
    # TEST 2: Construction / Civil Engineering Logistics
    # =========================================================================
    print("\n--- TEST 2: Construction / Civil Engineering Logistics ---")
    const_transcript = (
        "[14:15:00] Marcus: Hello everyone. Update on Foundation Block B: steel rebar inspection is finished and passed.\n"
        "[14:15:20] Marcus: However, concrete pouring scheduled for Wednesday is at risk because the batch plant reported aggregate shortages.\n"
        "[14:15:45] Elena: Why don't we source the aggregate from our secondary supplier in Oakville?\n"
        "[14:16:05] Marcus: Agreed, let's place the order with the Oakville supplier immediately.\n"
        "[14:16:25] Elena: I'll issue the Oakville purchase order before 5 PM today."
    )
    res_const = summarize_full_transcript_key_points(const_transcript, force=True)
    kps_const = res_const["key_points"]
    assert len(kps_const) >= 3, f"Expected at least 3 key points, got {len(kps_const)}: {kps_const}"

    # Check status report
    completed_found = any("rebar" in p["point"].lower() and ("finished" in p["point"].lower() or "passed" in p["point"].lower()) for p in kps_const)
    assert completed_found, f"Expected rebar inspection completion, got: {kps_const}"

    # Check multi-turn resolution (shortage addressed by Oakville supplier)
    resolution_found = any("oakville" in p["point"].lower() for p in kps_const)
    assert resolution_found, f"Expected Oakville aggregate resolution, got: {kps_const}"

    # Check Elena's purchase order commitment with 5 PM deadline
    elena_commit = any("purchase order" in p["point"].lower() and "5 pm" in p["point"].lower() for p in kps_const)
    assert elena_commit, f"Expected Elena purchase order before 5 PM, got: {kps_const}"
    print(f"[TEST 2 PASSED] Construction points extracted ({len(kps_const)} points):")
    for kp in kps_const:
        print(f"  - [{kp.get('timestamp') or 'N/A'}] {kp['speaker']}: {kp['point']}")

    # =========================================================================
    # TEST 3: Brand Marketing Campaign Strategy (Multi-speaker Modification)
    # =========================================================================
    print("\n--- TEST 3: Brand Marketing Campaign (Multi-speaker Modification) ---")
    mktg_transcript = (
        "[11:00:00] Liam: Hi Chloe. For our summer product launch, I propose allocating 60% of our ad budget to TikTok influencers and 40% to Meta.\n"
        "[11:00:25] Chloe: Given our target demographic of ages 18-24, I suggest shifting that to 75% TikTok and 25% Meta with a 5% YouTube contingency.\n"
        "[11:00:45] Liam: That aligns much better with our conversion data. Agreed, let's adopt the 75-25 split.\n"
        "[11:01:05] Chloe: I'll reach out to the top five TikTok agency reps to negotiate rates by Friday."
    )
    res_mktg = summarize_full_transcript_key_points(mktg_transcript, force=True)
    kps_mktg = res_mktg["key_points"]
    assert len(kps_mktg) >= 2, f"Expected at least 2 key points, got {len(kps_mktg)}: {kps_mktg}"

    # Verify synthesized modification
    split_found = any("75%" in p["point"] and "25%" in p["point"] for p in kps_mktg)
    assert split_found, f"Expected 75-25 budget split modification, got: {kps_mktg}"

    # Verify Chloe's Friday commitment
    rates_commit = any("tiktok" in p["point"].lower() and "friday" in p["point"].lower() for p in kps_mktg)
    assert rates_commit, f"Expected Chloe commitment by Friday, got: {kps_mktg}"
    print(f"[TEST 3 PASSED] Marketing points extracted ({len(kps_mktg)} points):")
    for kp in kps_mktg:
        print(f"  - [{kp.get('timestamp') or 'N/A'}] {kp['speaker']}: {kp['point']}")

    # =========================================================================
    # TEST 4: Legal & Regulatory Compliance
    # =========================================================================
    print("\n--- TEST 4: Legal & Regulatory Compliance ---")
    legal_transcript = (
        "[15:00:00] Attorney Vance: Good afternoon. The annual GDPR and CCPA privacy audit revealed three non-compliant cookie trackers on our marketing site.\n"
        "[15:00:25] Compliance Officer Mia: I recommend we replace the third-party trackers with privacy-preserving server-side analytics before the regulatory deadline on December 1st.\n"
        "[15:00:45] Attorney Vance: Agreed, server-side analytics ensures compliance and eliminates third-party tracking liabilities.\n"
        "[15:01:10] Compliance Officer Mia: I will draft the updated privacy disclosures and vendor compliance checklist by next Wednesday."
    )
    res_legal = summarize_full_transcript_key_points(legal_transcript, force=True)
    kps_legal = res_legal["key_points"]
    assert len(kps_legal) >= 2, f"Expected at least 2 key points, got {len(kps_legal)}: {kps_legal}"

    server_side = any("server-side analytics" in p["point"].lower() for p in kps_legal)
    assert server_side, f"Expected server-side analytics compliance key point, got: {kps_legal}"

    mia_commit = any("privacy disclosures" in p["point"].lower() and "wednesday" in p["point"].lower() for p in kps_legal)
    assert mia_commit, f"Expected Mia drafting privacy disclosures by Wednesday, got: {kps_legal}"
    print(f"[TEST 4 PASSED] Legal points extracted ({len(kps_legal)} points):")
    for kp in kps_legal:
        print(f"  - [{kp.get('timestamp') or 'N/A'}] {kp['speaker']}: {kp['point']}")

    # =========================================================================
    # TEST 5: Software Platform Kickoff (User's Exact Benchmark Conversation)
    # =========================================================================
    print("\n--- TEST 5: Software Platform Kickoff (Benchmark Conversation) ---")
    it_transcript = (
        "[10:00:00] Arjun: Good morning, Priya. Today, we need to finalize the creation of our new project, an AI-powered meeting intelligence platform. It should record meetings, identify speakers, generate summaries, and track decisions.\n"
        "[10:00:20] Priya: Good morning, Arjun. That sounds good. I suggest we build the frontend using React and the backend using FastAPI, and use PostgreSQL for data storage.\n"
        "[10:00:40] Arjun: Agreed. Let's divide the work. I'll handle user authentication, meeting creation, and meeting management. I'll also take responsibility for testing the backend APIs.\n"
        "[10:01:00] Priya: I'll work on the meeting interface, audio recording, speaker identification, and meeting summaries. I'll connect the frontend to the backend APIs once they're ready."
    )
    res_it = summarize_full_transcript_key_points(it_transcript, force=True)
    kps_it = res_it["key_points"]
    assert len(kps_it) >= 3, f"Expected at least 3 key points, got {len(kps_it)}: {kps_it}"

    # Verify project scope
    scope_found = any("meeting intelligence platform" in p["point"].lower() for p in kps_it)
    assert scope_found, f"Expected platform proposal, got: {kps_it}"

    # Verify technology agreement
    tech_found = any("react" in p["point"].lower() and "fastapi" in p["point"].lower() for p in kps_it)
    assert tech_found, f"Expected React and FastAPI agreement, got: {kps_it}"

    # Verify Arjun's responsibilities
    arjun_kps = [p for p in kps_it if "arjun" in (p.get("speaker") or "").lower()]
    assert len(arjun_kps) >= 1, f"Expected Arjun key points, got: {kps_it}"
    arjun_resp = any("authentication" in p["point"].lower() for p in arjun_kps)
    assert arjun_resp, f"Expected Arjun authentication responsibility, got: {arjun_kps}"

    # Verify Priya's responsibilities
    priya_kps = [p for p in kps_it if "priya" in (p.get("speaker") or "").lower()]
    assert len(priya_kps) >= 1, f"Expected Priya key points, got: {kps_it}"
    priya_resp = any("interface" in p["point"].lower() or "audio" in p["point"].lower() for p in priya_kps)
    assert priya_resp, f"Expected Priya interface responsibility, got: {priya_kps}"

    print(f"[TEST 5 PASSED] Software benchmark points extracted ({len(kps_it)} points):")
    for kp in kps_it:
        print(f"  - [{kp.get('timestamp') or 'N/A'}] {kp['speaker']}: {kp['point']}")

    # =========================================================================
    # TEST 6: End-to-End API Integration Verification
    # =========================================================================
    print("\n--- TEST 6: End-to-End API Integration via TestClient ---")
    host_token, host_id, _ = create_user("Executive Host", "exec")
    member_token, member_id, _ = create_user("Lead Engineer", "lead")
    h_headers = {"Authorization": f"Bearer {host_token}"}
    m_headers = {"Authorization": f"Bearer {member_token}"}

    create_res = client.post("/meetings", json={"title": "Operations & Logistics Q4", "transcript": ""}, headers=h_headers)
    assert create_res.status_code == 200, create_res.text
    meeting_card = create_res.json()
    meeting_id = meeting_card["id"]
    code = meeting_card["meeting_code"]

    # Member joins and is approved
    client.post("/meetings/join-request", json={"code": code}, headers=m_headers)
    client.post(f"/meetings/{meeting_id}/join-requests/{member_id}/approve", headers=h_headers)

    # 1. Host sends opening message (1 turn -> insufficient conversation)
    c1 = client.post(f"/meetings/{meeting_id}/contributions", json={"text": "Good morning team, let's start the operations review."}, headers=h_headers)
    assert c1.status_code == 200
    assert c1.json()["key_points_created"] == 0

    # 2. Member sends substantive problem & proposal
    c2 = client.post(
        f"/meetings/{meeting_id}/contributions",
        json={"text": "Warehouse shipping turnaround is delayed by 48 hours. I propose migrating our packing line to automated barcode sorters."},
        headers=m_headers
    )
    assert c2.status_code == 200

    # 3. Host agrees and assigns responsibility
    c3 = client.post(
        f"/meetings/{meeting_id}/contributions",
        json={"text": "Agreed, automated barcode sorters will cut turnaround in half. Lead Engineer, please finalize vendor quotes by Friday."},
        headers=h_headers
    )
    assert c3.status_code == 200

    # 4. Member commits
    c4 = client.post(
        f"/meetings/{meeting_id}/contributions",
        json={"text": "I will deliver the vendor comparison report by Friday afternoon."},
        headers=m_headers
    )
    assert c4.status_code == 200

    # Verify meeting detail has Key Points populated dynamically
    detail_res = client.get(f"/meetings/{meeting_id}", headers=h_headers)
    assert detail_res.status_code == 200
    detail = detail_res.json()
    kps = detail.get("key_points", [])
    assert len(kps) >= 2, f"Expected at least 2 Key Points in meeting detail, got {len(kps)}: {kps}"

    # Verify refresh-summary endpoint works cleanly
    ref_res = client.post(f"/meetings/{meeting_id}/refresh-summary", headers=h_headers)
    assert ref_res.status_code == 200
    assert ref_res.json()["key_points_created"] >= 2

    print(f"[TEST 6 PASSED] End-to-end API integration verified with {len(kps)} dynamic key points.")
    for kp in kps:
        print(f"  - [{kp.get('timestamp') or 'N/A'}] {kp.get('speaker')}: {kp.get('point_text')}")

    print("\n" + "=" * 80)
    print("ALL 6 DISCOURSE & KEY POINTS TESTS PASSED PERFECTLY!")
    print("=" * 80)

if __name__ == "__main__":
    run_tests()

