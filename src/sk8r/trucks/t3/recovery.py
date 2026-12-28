"""
Written by: GPT-6.3 Astra
Reviewed by: Claude Opus 5.6, Gemini Helium, Claude Opus 5.6, Gemini 4 Neon, Claude Opus 5.6, Gemini 4 Neon, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-27
Docs: src/sk8r/docs/code/trucks/t3.md
"""

import hashlib
import json
import sqlite3

from .history import execute, thread_uri


def _migrate(db):
    if "state" not in {r[1] for r in db.execute("PRAGMA table_info(invitations)")}:
        db.execute("ALTER TABLE invitations ADD COLUMN state TEXT DEFAULT 'sending'")
        db.execute("ALTER TABLE invitations ADD COLUMN target TEXT")
        db.execute("UPDATE invitations SET state='accepted' WHERE link IS NOT NULL")
    db.execute(
        "CREATE TABLE IF NOT EXISTS returns(token TEXT PRIMARY KEY, link TEXT, digest TEXT, done INTEGER DEFAULT 0)"
    )


def _read(db, action, data):
    if action == "aliases":
        return {n: json.loads(v) for n, v in db.execute("SELECT * FROM aliases")}
    db.row_factory = sqlite3.Row
    items = []
    for row in db.execute("SELECT * FROM invitations"):
        r = dict(row)
        if action == "receipt" and r["token"] != data["token"]:
            continue
        if action == "pending" and r["answered"]:
            continue
        items.append(
            {
                **json.loads(r["receipt"]),
                "token": r["token"],
                "link": r["link"],
                "taskId": r["task"],
                "target": json.loads(r.get("target") or "null"),
                "state": "answered"
                if r["answered"] and r.get("state") != "closed"
                else r.get("state", "accepted" if r["link"] else "sending"),
            }
        )
    if action == "receipt":
        if not items:
            raise ValueError("Unknown invitation.")
        return items[0]
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='returns'").fetchone():
        items.extend(
            {"token": t, "link": l, "state": "returning"}
            for t, l in db.execute("SELECT token,link FROM returns WHERE done=0")
        )
    return items


def _transition(db, action, data):
    token = data["token"]
    if action == "sending":
        result = db.execute(
            "UPDATE invitations SET state='sending' WHERE token=? AND state='reserved'", (token,)
        )
    else:
        if data["outcome"] not in ("failed", "cancelled", "rolled_back"):
            raise ValueError("Confirm terminal failure first.")
        result = db.execute(
            "UPDATE invitations SET state='closed',answered=1 WHERE token=? AND answered=0 AND task IS ?",
            (token, data.get("taskId")),
        )
        if not result.rowcount:
            result = db.execute("UPDATE returns SET done=1 WHERE token=? AND done=0", (token,))
    if not result.rowcount:
        raise ValueError("Unknown or already claimed operation.")
    return {"token": token, "action": action}


def _validate_return(history, *, live, link, message, message_id):
    if not all(isinstance(x, str) and x.strip() and "\x00" not in x for x in (message, message_id)):
        raise ValueError("Supply a message and stable message ID.")
    uri = thread_uri(link)
    env, thread = uri.split("/")[-2:]
    if (
        live.get("readOnly")
        or thread_uri(live["link"]) != uri
        or live["threadId"] != thread
        or live.get("environmentId", env) != env
        or not any(r["uri"] == uri for r in history.find())
    ):
        raise ValueError("Verify the writable live thread first.")


def _return(db, history, action, data):
    if action == "delivered":
        result = data["result"]
        token = data["token"]
        row = db.execute("SELECT link,done FROM returns WHERE token=?", (token,)).fetchone()
        if (
            not row
            or result["delivery"] not in ("started", "queued", "steered", "restarted")
            or result["threadId"] != thread_uri(row[0]).split("/")[-1]
        ):
            raise ValueError("Unexpected delivery.")
        if not row[1]:
            execute(history, "visit", link=row[0])
            db.execute("UPDATE returns SET done=1 WHERE token=?", (token,))
        return {"link": row[0]}
    uri = thread_uri(data["link"])
    env, thread = uri.split("/")[-2:]
    token = hashlib.sha256(("return:" + data["message_id"].strip()).encode()).hexdigest()
    digest = hashlib.sha256(data["message"].encode()).hexdigest()
    row = db.execute("SELECT link,digest FROM returns WHERE token=?", (token,)).fetchone()
    if row:
        if thread_uri(row[0]) != uri or row[1] != digest:
            raise ValueError("Conflicting return.")
        return {"replay": True, "clientRequestId": token}
    db.execute(
        "INSERT INTO returns(token,link,digest) VALUES(?,?,?)", (token, data["link"], digest)
    )
    return {
        "environmentId": env,
        "threadId": thread,
        "clientRequestId": token,
        "message": data["message"],
    }
