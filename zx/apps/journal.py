"""Transactional object store and recoverable outbox. Write authority never travels over MCP."""

import os
import sqlite3
import time
from datetime import datetime, timezone

from .runtime import ID, compact, require, run, sha, strict


class Journal:
    def __init__(self, path, installation):
        self.app = installation
        if not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        require(
            path.is_file() and not path.is_symlink() and (path.stat().st_mode & 0o077) == 0,
            "use a private journal file",
        )
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA synchronous=FULL;
            CREATE TABLE IF NOT EXISTS target (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), tenant TEXT, subject TEXT,
                binding TEXT, epoch INTEGER, active INTEGER);
            CREATE TABLE IF NOT EXISTS objects (
                scope TEXT PRIMARY KEY, version INTEGER, body BLOB);
            CREATE TABLE IF NOT EXISTS actions (
                operation TEXT PRIMARY KEY, scope TEXT, revision INTEGER, receipt BLOB, previous BLOB);
            CREATE TABLE IF NOT EXISTS outbox (
                operation TEXT PRIMARY KEY, adapter TEXT, message BLOB, status TEXT, proof BLOB);
        """)

    def close(self):
        self.db.close()

    def target(self):
        row = self.db.execute("SELECT * FROM target").fetchone()
        require(row and row["active"] and row["binding"] == self.app.id, "inactive or different installation")
        return row["epoch"]

    def lifecycle(self, operation, previous=None):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("SELECT * FROM target").fetchone()
            subject = self.app.policy["subject"]
            if not row:
                require(operation == "install", "install a profile first")
                self.db.execute(
                    "INSERT INTO target VALUES (1,?,?,?,1,1)", (self.app.tenant, subject, self.app.id)
                )
                return {"binding": self.app.id, "epoch": 1}
            require(row["tenant"] == self.app.tenant and row["subject"] == subject, "journal owner mismatch")
            require(
                operation in ("upgrade", "disable", "enable") and previous == row["binding"],
                "confirm the prior binding",
            )
            require(operation == "upgrade" or self.app.id == previous, "use upgrade to change the binding")
            if operation == "upgrade":
                require(
                    not self.db.execute("SELECT 1 FROM outbox WHERE status != 'delivered'").fetchone(),
                    "reconcile deliveries before changing binding",
                )
                require(
                    not self.db.execute("SELECT 1 FROM objects WHERE body != ?", (compact({}),)).fetchone(),
                    "nonempty state requires an explicit migration",
                )
            self.db.execute(
                "UPDATE target SET binding=?,epoch=epoch+1,active=?",
                (self.app.id, int(operation != "disable")),
            )
            return {"binding": self.app.id, "epoch": row["epoch"] + 1, "active": operation != "disable"}

    def checkpoint(self):
        """Freeze writes and transfer only committed objects, never grants or outbound deliveries."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            epoch = self.target()
            require(
                not self.db.execute("SELECT 1 FROM outbox WHERE status != 'delivered'").fetchone(),
                "reconcile deliveries first",
            )
            rows = self.db.execute("SELECT * FROM objects ORDER BY scope")
            snapshot = {
                "schema": "transcend.state/1",
                "tenant": self.app.tenant,
                "subject": self.app.policy["subject"],
                "application": self.app.binding["artifacts"]["application.json"],
                "epoch": epoch,
                "objects": [
                    {"scope": r["scope"], "version": r["version"], "state": strict(r["body"])} for r in rows
                ],
            }
            self.db.execute("UPDATE target SET active=0,epoch=epoch+1")
            return {"snapshot": snapshot, "approval": sha(compact(snapshot))}

    def restore(self, snapshot, approval):
        require(
            sha(compact(snapshot)) == approval
            and snapshot["schema"] == "transcend.state/1"
            and snapshot["tenant"] == self.app.tenant
            and snapshot["subject"] == self.app.policy["subject"]
            and snapshot["application"] == self.app.binding["artifacts"]["application.json"],
            "wrong checkpoint",
        )
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            require(
                self.target() == 1 and not self.db.execute("SELECT 1 FROM objects").fetchone(),
                "restore requires a fresh installation",
            )
            for obj in snapshot["objects"]:
                require(
                    ID.fullmatch(obj["scope"])
                    and type(obj["version"]) is int
                    and obj["version"] > 0
                    and isinstance(obj["state"], dict),
                    "invalid state",
                )
                self.db.execute(
                    "INSERT INTO objects VALUES (?,?,?)",
                    (obj["scope"], obj["version"], compact(obj["state"])),
                )
            self.db.execute("UPDATE target SET epoch=?", (snapshot["epoch"] + 1,))
            return {"restored": len(snapshot["objects"]), "checkpoint": approval}

    def snapshot(self, scope):
        require(ID.fullmatch(scope), "invalid object scope")
        row = self.db.execute("SELECT * FROM objects WHERE scope=?", (scope,)).fetchone()
        return (row["version"], strict(row["body"])) if row else (0, {})

    def proposal(self, action, args, scope, clock=None):
        epoch = self.target()
        require(action in self.app.policy.get("actions", {}), "checkout can only be committed in the shop")
        spec = self.app.policy["actions"][action]
        require(spec.get("stateful") or spec.get("delivery"), "nothing to commit")
        revision, state = self.snapshot(scope)
        now = clock or datetime.now(timezone.utc).isoformat(timespec="seconds")
        result = self.app.preview(action, args, state=state, clock=now)
        record = {
            "binding": self.app.id,
            "epoch": epoch,
            "scope": scope,
            "revision": revision,
            "clock": now,
            "action": action,
            "args": args,
            "stateDigest": sha(compact(result["state"])),
            "value": result["value"],
            "effects": result["effects"],
            "delivery": bool(spec.get("delivery")),
        }
        return {"plan": record, "approval": sha(compact(record))}, result["state"]

    def lookup(self, operation):
        row = self.db.execute("SELECT receipt FROM actions WHERE operation=?", (operation,)).fetchone()
        require(row, "operation not found")
        delivery = self.db.execute(
            "SELECT status,proof FROM outbox WHERE operation=?", (operation,)
        ).fetchone()
        return {
            "receipt": strict(row[0]),
            "status": delivery[0] if delivery else "local",
            "proof": strict(delivery[1]) if delivery and delivery[1] else None,
        }

    def apply(self, plan, approval):
        require(sha(compact(plan)) == approval and plan["binding"] == self.app.id, "proposal digest mismatch")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            require(self.target() == plan["epoch"], "deployment changed")
            if self.db.execute("SELECT 1 FROM actions WHERE operation=?", (approval,)).fetchone():
                return self.lookup(approval)
            stamp = datetime.fromisoformat(plan["clock"])
            require(
                0 <= time.time() - stamp.timestamp() <= 300
                and stamp.date() == datetime.now(timezone.utc).date(),
                "proposal expired",
            )
            scope = plan["scope"]
            rev, before = self.snapshot(scope)
            require(rev == plan["revision"], "stale proposal")
            verified, state = self.proposal(plan["action"], plan["args"], scope, plan["clock"])
            require(verified["approval"] == approval, "decision changed")
            self.db.execute("INSERT OR REPLACE INTO objects VALUES (?,?,?)", (scope, rev + 1, compact(state)))
            receipt = {
                "operation": approval,
                "binding": self.app.id,
                "action": plan["action"],
                "scope": scope,
                "revision": rev + 1,
                "committedAt": int(time.time()),
                "stateDigest": plan["stateDigest"],
                "effectDigest": sha(compact(plan["effects"])),
            }
            self.db.execute(
                "INSERT INTO actions VALUES (?,?,?,?,?)",
                (approval, scope, rev + 1, compact(receipt), compact(before)),
            )
            if plan["delivery"]:
                adapter = self.app.policy["actions"][plan["action"]]["delivery"]
                message = {
                    "tenant": self.app.tenant,
                    "subject": self.app.policy["subject"],
                    "scope": scope,
                    "action": plan["action"],
                    "key": approval,
                    "effects": plan["effects"],
                    "value": plan["value"],
                }
                self.db.execute(
                    "INSERT INTO outbox VALUES (?,?,?,'pending',NULL)", (approval, adapter, compact(message))
                )
            return self.lookup(approval)

    def compensate(self, operation):
        """Restore the most recent local state only. Never undo external actions silently."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.target()
            item = self.lookup(operation)
            receipt = item["receipt"]
            require(
                item["status"] == "local" and receipt["binding"] == self.app.id,
                "external compensation required",
            )
            scope = receipt["scope"]
            rev, state = self.snapshot(scope)
            require(rev == receipt["revision"], "newer changes exist")
            before = self.db.execute(
                "SELECT previous FROM actions WHERE operation=?", (operation,)
            ).fetchone()[0]
            key = sha(("undo:" + operation).encode())
            self.db.execute("UPDATE objects SET version=?,body=? WHERE scope=?", (rev + 1, before, scope))
            proof = {
                "operation": key,
                "binding": self.app.id,
                "reverses": operation,
                "revision": rev + 1,
                "scope": scope,
                "stateDigest": sha(before),
            }
            self.db.execute(
                "INSERT INTO actions VALUES (?,?,?,?,?)",
                (key, scope, rev + 1, compact(proof), compact(state)),
            )
            return self.lookup(key)

    def deliver(self, operation, reconcile=False):
        """A lost acknowledgement stays uncertain until a provider confirms the outcome."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.target()
            require(self.app.measure() == self.app.binding, "provider changed")
            row = self.db.execute("SELECT * FROM outbox WHERE operation=?", (operation,)).fetchone()
            require(row, "unknown delivery")
            if row["status"] == "delivered":
                return self.lookup(operation)
            require(row["status"] == ("uncertain" if reconcile else "pending"), "reconcile before retrying")
            self.db.execute("UPDATE outbox SET status='uncertain' WHERE operation=?", (operation,))
        payload = strict(row["message"])
        target = self.app.policy["actions"][payload["action"]]["delivery"]
        require(target == row["adapter"] and payload["key"] == operation, "delivery mismatch")
        result = run([target], dict(payload, operation="lookup" if reconcile else "deliver"))
        require(result.get("key") == operation, "provider receipt mismatch")
        if result.get("status") == "delivered" and result.get("reference"):
            status = "delivered"
        elif reconcile and result.get("status") == "absent":
            status = "pending"
        else:
            raise ValueError("unconfirmed delivery")
        with self.db:
            self.db.execute(
                "UPDATE outbox SET status=?,proof=? WHERE operation=? AND status='uncertain'",
                (status, compact(result), operation),
            )
        return self.lookup(operation)
