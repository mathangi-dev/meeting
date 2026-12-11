import sqlite3
import os

paths = [
    os.path.join(os.path.dirname(__file__), "meeting_intelligence.db"),
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "meeting_intelligence.db"))
]

for p in paths:
    if not os.path.exists(p):
        continue
    print("Migrating:", p)
    conn = sqlite3.connect(p)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(meetings)")
    cols = [r[1] for r in cur.fetchall()]
    if "session_number" not in cols:
        print("Adding session_number to", p)
        cur.execute("ALTER TABLE meetings ADD COLUMN session_number INTEGER DEFAULT 1")
        conn.commit()

    cur.execute("SELECT DISTINCT project_id FROM meetings WHERE project_id IS NOT NULL")
    pids = [r[0] for r in cur.fetchall()]
    for pid in pids:
        cur.execute("SELECT id FROM meetings WHERE project_id = ? ORDER BY created_at ASC, id ASC", (pid,))
        m_rows = cur.fetchall()
        for idx, (mid,) in enumerate(m_rows, start=1):
            cur.execute("UPDATE meetings SET session_number = ? WHERE id = ?", (idx, mid))
    cur.execute("UPDATE meetings SET session_number = 1 WHERE project_id IS NULL AND session_number IS NULL")
    conn.commit()
    conn.close()
    print("Done:", p)
