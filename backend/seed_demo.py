"""Create a small local demo workspace.

Demo credentials: demo@threadline.local / DemoPass123!
This account is separate from accounts created by normal registration.
"""
import requests

BASE = "http://127.0.0.1:8000"
EMAIL = "demo@threadline.local"
PASSWORD = "DemoPass123!"
MEETINGS = [
    {"title": "Demo · Kickoff & Tech Stack", "transcript": "[02:10] Hary: For the database, we'll use MySQL.\n[02:20] Neelakandan: Sounds good, MySQL is a solid default choice."},
    {"title": "Demo · Performance Review", "transcript": "[14:05] Neelakandan: We're seeing a performance issue with the current MySQL setup under load.\n[18:42] Hary: Let's move to PostgreSQL because of the performance issue.\n[19:00] Neelakandan: Agreed, PostgreSQL should handle our query patterns better."},
    {"title": "Demo · Confirmation", "transcript": "[05:30] Hary: To confirm, we decided to use PostgreSQL going forward.\n[05:40] Sarmitha: Understood, I'll update the infrastructure docs."},
]

def main():
    try:
        r = requests.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=5)
        if r.status_code != 200:
            r = requests.post(f"{BASE}/auth/register", json={"name": "Demo Head", "email": EMAIL, "password": PASSWORD}, timeout=5)
        r.raise_for_status()
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        for item in MEETINGS:
            existing = requests.get(f"{BASE}/meetings", headers=headers, timeout=5).json()
            if any(m["title"] == item["title"] for m in existing):
                print(f"Skipped existing: {item['title']}")
                continue
            meeting = requests.post(f"{BASE}/meetings", headers=headers, json=item, timeout=5)
            meeting.raise_for_status()
            mid = meeting.json()["id"]
            result = requests.post(f"{BASE}/meetings/{mid}/analyze", headers=headers, timeout=20)
            result.raise_for_status()
            print(f"Created {item['title']} — {len(result.json())} decision(s)")
        print(f"\nDemo workspace ready. Log in with {EMAIL} / {PASSWORD}")
    except requests.RequestException as exc:
        print("Could not seed demo data. Start the backend first at http://127.0.0.1:8000")
        print(exc)

if __name__ == "__main__":
    main()
