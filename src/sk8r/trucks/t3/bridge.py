"""
Written by: GPT-6.3 Astra
Reviewed by: Claude Opus 5.6, Gemini Helium, Claude Opus 5.6, Gemini Helium, Claude Opus 5.6, Gemini 4 Neon, Claude Opus 5.6, Gemini 4 Neon, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-27
Docs: src/sk8r/docs/code/trucks/t3.md
"""

import hashlib
import json
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

from sk8r.core.errors import Sk8rError
from sk8r.crewmate.store import ConversationMap, _database, _has_data, project_map

from . import prepare_wrap_up, settlement_status
from .crewmate import _targets, plan
from .history import execute, thread_uri
from .recovery import _migrate, _read, _return, _transition, _validate_return


def eligible(catalog: dict) -> list[dict]:
    caller = catalog.get("inheritedProviderInstanceId")
    return [
        p
        for p in catalog["providers"]
        if p.get("canRunChildTask") is True
        and (p["providerInstanceId"] == caller or p.get("canRunCrossProviderChildTask") is True)
    ]


def key(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


class Bridge:
    def __init__(self, history: ConversationMap):
        self.history = history

    @staticmethod
    def wrap_up(host, root: Path, **request) -> dict:
        """Bind the harness handoff to the current T3 thread only."""
        expected_thread_id = request.get("expected_thread_id")
        if not expected_thread_id or host.t3_thread_list().get("currentThreadId") != expected_thread_id:
            raise ValueError("Verify the active T3 thread before wrap-up.")
        pending = prepare_wrap_up(root, **request)
        try:
            if host.t3_thread_list().get("currentThreadId") != expected_thread_id:
                raise ValueError("T3 thread changed during wrap-up.")
            result = host.t3_thread_organize(**pending["arguments"])
            status = settlement_status(result, expected_thread_id=expected_thread_id)
        except Exception as error:
            raise RuntimeError(
                f"Wrap-up incomplete after handoff {pending['handoff_id']}. "
                "Check T3 before retrying settlement."
            ) from error
        return {k: pending[k] for k in ("handoff_id", "handoff_project")} | {"status": status}

    def consult(self, host, **request):
        batch = self.run("invite", catalog=host.orchestrator_capabilities(), **request)
        for item in batch:
            if item.get("replay"):
                continue
            try:
                self.run("sending", token=item["token"])
                result = host.delegate_task(**item.pop("dispatch"))
                if not isinstance(result, dict):
                    raise TypeError("Missing dispatch receipt.")
                item["result"] = result
                item.update(self.run("accepted", token=item["token"], result=result))
                if result["status"] == "completed":
                    self.run("complete", token=item["token"], result=result)
            except (
                ValueError,
                OSError,
                RuntimeError,
                sqlite3.Error,
                KeyError,
                TypeError,
                AttributeError,
            ) as exc:
                item["error"] = type(exc).__name__
                item["reconcile"] = True
        return batch

    def resume(self, host, link: str, message: str, *, message_id: str):
        live = host.lookup(thread_uri(link))
        args = self.run("resume", live=live, link=link, message=message, message_id=message_id)
        if args.get("replay"):
            return args
        result = host.t3_thread_send(**args)
        if result.get("delivery") in ("started", "queued", "steered", "restarted"):
            self.run("delivered", token=args["clientRequestId"], result=result)
        return result

    def run(self, action: str, **data: Any) -> Any:
        path = self.history.path.with_suffix(".t3.sqlite3")
        if action not in {
            "invite",
            "alias",
            "aliases",
            "pending",
            "sending",
            "accepted",
            "complete",
            "close",
            "resume",
            "delivered",
            "receipt",
        }:
            raise ValueError("Unknown action.")
        new = not _has_data(path)
        if new and action in ("aliases", "pending"):
            return {} if action == "aliases" else []
        if new and action not in ("alias", "invite", "resume"):
            raise ValueError("Unknown invitation.")
        if action == "alias":
            if not re.fullmatch("[a-z0-9_-]{1,160}", data["name"]):
                raise ValueError("Use a lowercase alias.")
            if new and data["pair"] is None:
                return {"name": data["name"], "pair": None}
        if action == "alias" and data["pair"] is not None:
            _targets(eligible(data["catalog"]), {data["name"]: data["pair"]})
            if tuple(data["pair"]) not in _targets(eligible(data["catalog"]), {}):
                raise ValueError("Unavailable target.")
        if action == "resume":
            _validate_return(self.history, **data)
        if new and action == "invite":
            self._invite(None, {}, **data)
        readonly = action in ("aliases", "pending", "receipt")
        if readonly:
            try:
                with closing(_database(path, readonly=True)) as db:
                    return _read(db, action, data)
            except sqlite3.OperationalError as exc:
                if getattr(exc, "sqlite_errorcode", None) != sqlite3.SQLITE_READONLY_ROLLBACK:
                    raise
                with closing(_database(path)) as db:
                    return _read(db, action, data)
        with closing(_database(path, create=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS aliases(name TEXT PRIMARY KEY, pair TEXT)")
            db.execute("""CREATE TABLE IF NOT EXISTS invitations(
                token TEXT PRIMARY KEY, event TEXT, fingerprint TEXT, receipt TEXT, link TEXT UNIQUE, task TEXT UNIQUE,
                answered INTEGER DEFAULT 0)""")
            _migrate(db)
            aliases = {n: json.loads(v) for n, v in db.execute("SELECT * FROM aliases")}
            if action == "alias":
                name, pair = data["name"], data["pair"]
                if pair is None:
                    db.execute("DELETE FROM aliases WHERE name=?", (name,))
                else:
                    db.execute(
                        "INSERT OR REPLACE INTO aliases VALUES (?,?)", (name, json.dumps(pair))
                    )
                return {"name": name, "pair": pair}
            if action == "invite":
                return self._invite(db, aliases, **data)
            if action in ("resume", "delivered"):
                return _return(db, self.history, action, data)
            if action in ("sending", "close"):
                return _transition(db, action, data)
            token = data["token"]
            row = db.execute(
                "SELECT receipt,link,task,fingerprint,state FROM invitations WHERE token=?",
                (token,),
            ).fetchone()
            if not row:
                raise ValueError("Unknown invitation.")
            receipt, link, task, fingerprint, state = row
            if state in ("closed", "reserved"):
                raise ValueError("Invitation has not been sent or was closed.")
            if action == "accepted":
                result = data["result"]
                target = {
                    "providerInstanceId": result["providerInstanceId"],
                    "model": result["model"],
                }
                if key(target) != fingerprint or result.get("executedModel") not in (
                    None,
                    target["model"],
                ):
                    raise ValueError("Unexpected T3 target.")
                if result["status"] not in (
                    "preparing",
                    "starting",
                    "queued",
                    "running",
                    "waiting",
                    "completed",
                ):
                    raise ValueError("Dispatch failed. Reconcile before retry.")
                candidate, identifier = result["link"], result["taskId"]
                if (
                    not isinstance(identifier, str)
                    or not identifier.strip()
                    or "\x00" in identifier
                    or thread_uri(candidate).split("/")[-1] != result["childThreadId"]
                ):
                    raise ValueError("Invalid T3 receipt.")
                if link and (thread_uri(link) != thread_uri(candidate) or task != identifier):
                    raise ValueError("Conflicting dispatch.")
                link, task = candidate, identifier
                db.execute(
                    "UPDATE invitations SET link=?,task=?,state='accepted' WHERE token=?",
                    (link, task, token),
                )
            elif (
                not link
                or data["result"]["taskId"] != task
                or data["result"]["status"] != "completed"
            ):
                raise ValueError("Expected completion for the registered task.")
        execute(self.history, link=link, **json.loads(receipt))
        if action == "complete":
            summary = data["result"].get("summary")
            if isinstance(summary, str) and summary.strip() and not any(
                r["uri"] == thread_uri(link) and r["contribution"] for r in self.history.find()
            ):
                execute(self.history, "reply", link=link, contribution=summary)
            with closing(_database(path)) as db, db:
                db.execute("UPDATE invitations SET answered=1 WHERE token=?", (token,))
        return {"link": link, "taskId": task}

    def _invite(
        self, db, aliases, *, catalog, message_id, request, topic, origin, context, searched=()
    ):
        if not isinstance(message_id, str) or not message_id.strip() or "\x00" in message_id:
            raise ValueError("Supply the original user message ID.")
        jobs = plan(
            request,
            topic,
            origin,
            context,
            providers=eligible(catalog),
            aliases=aliases,
            tracked=True,
            searched=searched,
        )
        if db is None:
            return []
        event = key(message_id.strip())
        legacy = key(thread_uri(origin), message_id)
        if db.execute("SELECT 1 FROM invitations WHERE event=?", (legacy,)).fetchone():
            event = legacy
        count = db.execute("SELECT COUNT(*) FROM invitations WHERE event=?", (event,)).fetchone()[0]
        if count and count != len(jobs):
            raise ValueError("Changed invitation group.")
        output = []
        for i, job in enumerate(jobs):
            token = key(event, i)
            raw = job["dispatch"]
            assert isinstance(raw, dict)
            dispatch = dict(raw, clientRequestId=token)
            fingerprint = key(dispatch["target"])
            receipt = json.dumps(job["history"])
            old = db.execute(
                "SELECT receipt,link,task,fingerprint,state FROM invitations WHERE token=?",
                (token,),
            ).fetchone()
            if old:
                previous = json.loads(old[0])
                current = json.loads(receipt)
                if (
                    thread_uri(previous.pop("origin")) != thread_uri(current.pop("origin"))
                    or previous != current
                    or old[3] != fingerprint
                ):
                    raise ValueError("Message changed. Reconcile the original invitation.")
                if old[4] == "reserved":
                    output.append({"token": token, "dispatch": dispatch})
                    continue
                output.append({"token": token, "link": old[1], "taskId": old[2], "replay": True})
            else:
                db.execute(
                    "INSERT INTO invitations(token,event,fingerprint,receipt,state,target) VALUES (?,?,?,?,'reserved',?)",
                    (token, event, fingerprint, receipt, json.dumps(dispatch["target"])),
                )
                output.append({"token": token, "dispatch": dispatch})
        return output


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin.buffer)
        action = data.pop("action")
        if action == "wrap_up":
            response = prepare_wrap_up(Path.cwd(), **data)
        elif action == "settlement":
            response = {"status": settlement_status(**data)}
        else:
            response = Bridge(ConversationMap(project_map(Path.cwd()))).run(action, **data)
        print(json.dumps(response))
    except (KeyError, TypeError, ValueError, AttributeError, OSError, sqlite3.Error, Sk8rError) as error:
        sys.exit(str(error))
