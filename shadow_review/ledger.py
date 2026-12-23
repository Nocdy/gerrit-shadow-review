import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager

from .controls import Controls

_SCHEMA = "ledger_schema"
_SCHEMA_VER = 2
_POLICY_DEFAULT = {"policy_version": 1}
_JOB_FIELDS = (
    "change", "project", "patch_set", "revision_sha", "base_sha",
    "branch", "uploader_id", "route", "policy_version", "requirement_id",
    "build_branch", "config_id", "mode", "instance", "parent_sha",
)


class Ledger(Controls):
    def __init__(self, path):
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.lock = threading.RLock()
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        with self.conn:
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS gr_jobs"
                "(id TEXT PRIMARY KEY, number INTEGER, generation INTEGER, body TEXT)")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS gr_meta"
                "(k TEXT PRIMARY KEY, v TEXT)")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS gr_events"
                "(jid TEXT, ts REAL, kind TEXT)")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS gr_intents"
                "(jid TEXT, k TEXT, status TEXT, PRIMARY KEY(jid,k))")
        sv = self.meta(_SCHEMA)
        if sv is None:
            self.put_meta(_SCHEMA, _SCHEMA_VER)
        elif sv != _SCHEMA_VER:
            raise RuntimeError(
                f"schema version {sv} != {_SCHEMA_VER}")

    def close(self):
        with self.lock:
            self.conn.close()

    # ── transaction helpers ──────────────────────────────────────────────

    @contextmanager
    def tx(self):
        with self.lock:
            if self.conn.in_transaction:
                yield self
                return
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    # ── meta ─────────────────────────────────────────────────────────────

    def meta(self, key, default=None):
        with self.lock:
            row = self.conn.execute(
                "SELECT v FROM gr_meta WHERE k=?", (key,)).fetchone()
        if row is None:
            return default
        return json.loads(row[0])

    def put_meta(self, key, value):
        with self.tx():
            self.conn.execute(
                "INSERT OR REPLACE INTO gr_meta(k,v) VALUES(?,?)",
                (key, json.dumps(value)))

    # ── write / read ─────────────────────────────────────────────────────

    def write(self, job, kind):
        jid = job["id"]
        with self.tx():
            row = self.conn.execute(
                "SELECT generation FROM gr_jobs WHERE id=?", (jid,)).fetchone()
            gen = row[0] if row else job.get("generation", 1)
            body = json.dumps(job)
            if row:
                self.conn.execute(
                    "UPDATE gr_jobs SET body=? WHERE id=?", (body, jid))
            else:
                self.conn.execute(
                    "INSERT INTO gr_jobs(id,number,generation,body) VALUES(?,?,?,?)",
                    (jid, job.get("change"), gen, body))
            self.conn.execute(
                "INSERT INTO gr_events(jid,ts,kind) VALUES(?,?,?)",
                (jid, time.time(), kind))

    def latest(self, change):
        with self.lock:
            row = self.conn.execute(
                "SELECT body FROM gr_jobs WHERE number=? "
                "ORDER BY generation DESC LIMIT 1",
                (change,)).fetchone()
        if row is None:
            return None
        return json.loads(row[0])

    def get(self, jid):
        with self.lock:
            row = self.conn.execute(
                "SELECT body FROM gr_jobs WHERE id=?", (jid,)).fetchone()
        if row is None:
            return None
        return json.loads(row[0])

    def list_jobs(self):
        with self.lock:
            rows = self.conn.execute(
                "SELECT body FROM gr_jobs ORDER BY number,generation").fetchall()
        return [json.loads(r[0]) for r in rows]

    def events(self, jid):
        with self.lock:
            rows = self.conn.execute(
                "SELECT ts,kind FROM gr_events WHERE jid=? ORDER BY ts",
                (jid,)).fetchall()
        return [{"ts": r[0], "kind": r[1]} for r in rows]

    def policy(self):
        return self.meta("policy", _POLICY_DEFAULT)

    def taken(self, change):
        return self.meta(f"taken:{change}", False)

    def current(self, jid):
        job = self.get(jid)
        if job is None:
            return False
        ch = job["change"]
        lat = self.latest(ch)
        if lat is None or lat["generation"] != job["generation"]:
            return False
        if self.taken(ch):
            return False
        if job.get("state") in ("PAUSED", "CLOSED", "SUPERSEDED", "REQUEUE"):
            return False
        pol = self.policy()
        if job.get("policy_version") != pol.get("policy_version"):
            return False
        return True

    # ── observe ──────────────────────────────────────────────────────────

    def observe(self, snap, route, cfg):
        ch = snap["change"]
        ps = snap["patch_set"]
        sha = snap["revision_sha"]
        base = snap["base_sha"]
        branch = snap["branch"]
        uid = snap["uploader_id"]
        pol = self.policy()
        pv = pol["policy_version"]
        cid = cfg.get("config_id", "")
        mode = cfg.get("mode", "shadow")

        with self.tx():
            rows = self.conn.execute(
                "SELECT body FROM gr_jobs WHERE number=? "
                "ORDER BY generation DESC", (ch,)).fetchall()
            existing = [json.loads(r[0]) for r in rows]

            if not existing:
                return self._new_job(
                    snap, route, cfg, pv, cid, mode, 1)

            latest = existing[0]
            lps = latest["patch_set"]
            lsha = latest["revision_sha"]
            lbase = latest["base_sha"]
            lbranch = latest["branch"]
            luid = latest["uploader_id"]
            lroute = latest["route"]
            lpv = latest["policy_version"]
            lcid = latest["config_id"]
            lmode = latest["mode"]
            lst = latest["state"]

            # lower patch set → error
            if ps < lps:
                raise ValueError(
                    f"patch_set {ps} < latest {lps} for change {ch}")

            # same patch, different SHA → error
            if ps == lps and sha != lsha:
                raise ValueError(
                    f"revision_sha changed on same patch_set for change {ch}")

            # check unresolved intents (UNKNOWN reconciliation)
            irow = self.conn.execute(
                "SELECT status FROM gr_intents WHERE jid=? AND status NOT IN ('ACK')",
                (latest["id"],)).fetchone()
            if irow is not None:
                if lst != "UNKNOWN":
                    latest["state"] = "UNKNOWN"
                    latest["version"] = latest.get("version", 1) + 1
                    self._update_body(latest)
                    self.conn.execute(
                        "INSERT INTO gr_events(jid,ts,kind) VALUES(?,?,?)",
                        (latest["id"], time.time(), "UNKNOWN"))
                return latest

            # check for pending intents / UNKNOWN
            if lst == "UNKNOWN":
                return latest

            # MERGED with same version → no rebuild
            if lst == "MERGED" and ps == lps and sha == lsha:
                return latest

            # reuse conditions: same patch, same everything
            same = (ps == lps and sha == lsha and base == lbase
                    and branch == lbranch and uid == luid
                    and route == lroute and pv == lpv
                    and cid == lcid and mode == lmode
                    and snap.get("instance") == latest.get("instance")
                    and snap.get("parent_sha") == latest.get("parent_sha"))

            if same and snap.get("status") == "MERGED":
                if lst != "MERGED":
                    latest["state"] = "MERGED"
                    latest["version"] = latest.get("version", 1) + 1
                    self._update_body(latest)
                    self.conn.execute(
                        "INSERT INTO gr_events(jid,ts,kind) VALUES(?,?,?)",
                        (latest["id"], time.time(), "MERGED"))
                return latest

            if same and not snap.get("wip") and snap.get("status") != "ABANDONED" and lst not in ("PAUSED", "CLOSED", "SUPERSEDED", "REQUEUE"):
                return latest

            # same identity but snap is WIP or ABANDONED → transition active job
            if same and (snap.get("wip") or snap.get("status") == "ABANDONED"):
                if lst not in ("PAUSED", "CLOSED"):
                    new_state = "PAUSED" if snap.get("wip") else "CLOSED"
                    latest["state"] = new_state
                    latest["version"] = latest.get("version", 1) + 1
                    self._update_body(latest)
                    self.conn.execute(
                        "INSERT INTO gr_events(jid,ts,kind) VALUES(?,?,?)",
                        (latest["id"], time.time(), new_state))
                return latest

            # new generation needed (re-Ready after pause/close)
            gen = latest["generation"] + 1
            latest["state"] = "SUPERSEDED"
            latest["version"] = latest.get("version", 1) + 1
            self._update_body(latest)
            self.conn.execute(
                "INSERT INTO gr_events(jid,ts,kind) VALUES(?,?,?)",
                (latest["id"], time.time(), "SUPERSEDED"))

            return self._new_job(
                snap, route, cfg, pv, cid, mode, gen)

    def _new_job(self, snap, route, cfg, pv, cid, mode, gen):
        jid = uuid.uuid4().hex
        now = time.time()
        wip = snap.get("wip", False)
        status = snap.get("status", "")
        if status == "MERGED":
            state = "MERGED"
        elif wip:
            state = "PAUSED"
        elif status in ("ABANDONED", "CLOSED"):
            state = "CLOSED"
        else:
            state = "PENDING"
        job = {
            "id": jid,
            "change": snap["change"],
            "project": snap["project"],
            "patch_set": snap["patch_set"],
            "revision_sha": snap["revision_sha"],
            "base_sha": snap["base_sha"],
            "branch": snap["branch"],
            "uploader_id": snap["uploader_id"],
            "instance": snap.get("instance"),
            "parent_sha": snap.get("parent_sha"),
            "generation": gen,
            "route": route,
            "policy_version": pv,
            "config_id": cid,
            "mode": mode,
            "requirement_id": snap.get("requirement_id"),
            "build_branch": snap.get("build_branch"),
            "state": state,
            "created": now,
            "updated": now,
            "deadline": now + cfg.get("deadline_seconds", 3600),
            "retry_at": 0,
            "attempts": 0,
            "version": 1,
            "checks": {},
            "result": {},
            "human": None,
            "taken": self.taken(snap["change"]),
        }
        body = json.dumps(job)
        self.conn.execute(
            "INSERT INTO gr_jobs(id,number,generation,body) VALUES(?,?,?,?)",
            (jid, job["change"], gen, body))
        self.conn.execute(
            "INSERT INTO gr_events(jid,ts,kind) VALUES(?,?,?)",
            (jid, now, "CREATED"))
        return job

    def _update_body(self, job):
        self.conn.execute(
            "UPDATE gr_jobs SET body=? WHERE id=? AND generation=?",
            (json.dumps(job), job["id"], job["generation"]))

    # ── save (CAS) ───────────────────────────────────────────────────────

    def save(self, job):
        jid = job["id"]
        gen = job["generation"]
        ver = job["version"]

        with self.tx():
            pol = self.policy()
            pv = pol["policy_version"]

            row = self.conn.execute(
                "SELECT body FROM gr_jobs WHERE id=? AND generation=?",
                (jid, gen)).fetchone()
            if row is None:
                raise ValueError(f"CAS fail: job {jid} gen {gen} not found")
            cur = json.loads(row[0])

            # only allow latest generation
            lat = self.latest(cur["change"])
            if lat is None or lat["generation"] != gen:
                raise ValueError(
                    f"CAS fail: job {jid} gen {gen} is not the latest generation")

            if cur["version"] != ver:
                raise ValueError(
                    f"CAS fail: version mismatch {cur['version']} != {ver}")
            if cur["policy_version"] != pv:
                raise ValueError("CAS fail: policy version changed")
            if cur.get("state") in ("PAUSED", "CLOSED", "SUPERSEDED"):
                raise ValueError("CAS fail: job is terminal")
            if cur.get("state") in ("SHADOW_DONE", "HOLD", "APPROVED", "MERGED", "REQUEUE"):
                raise ValueError("CAS fail: job is terminal")
            if cur.get("taken") and not job.get("taken"):
                raise ValueError("CAS fail: late worker on taken job")

            # preserve identity and human fields from database
            new = dict(job)
            for field in _JOB_FIELDS:
                new[field] = cur[field]
            new["human"] = cur["human"]
            new["taken"] = cur["taken"]
            new["created"] = cur["created"]
            new["deadline"] = cur["deadline"]
            new["version"] = ver + 1
            new["updated"] = time.time()
            new["generation"] = gen
            new["policy_version"] = pv

            self._update_body(new)
            self.conn.execute(
                "INSERT INTO gr_events(jid,ts,kind) VALUES(?,?,?)",
                (jid, new["updated"], new.get("state", "SAVED")))

            job.update(new)
            return new

    # ── intent / receipt / action_status / cooldown ──────────────────────

    def intent(self, jid, key):
        with self.tx():
            if not self.current(jid):
                return False
            row = self.conn.execute(
                "SELECT status FROM gr_intents WHERE jid=? AND k=?",
                (jid, key)).fetchone()
            if row is not None:
                return False
            self.conn.execute(
                "INSERT INTO gr_intents(jid,k,status) VALUES(?,?,?)",
                (jid, key, "INTENT"))
            return True

    def receipt(self, jid, key, status):
        if status not in ("ACK", "UNKNOWN"):
            raise ValueError(f"invalid receipt status: {status}")
        with self.tx():
            row = self.conn.execute(
                "SELECT status FROM gr_intents WHERE jid=? AND k=?",
                (jid, key)).fetchone()
            if row is None:
                return
            cur = row[0]
            # ACK never downgrades
            if cur == "ACK":
                return
            self.conn.execute(
                "UPDATE gr_intents SET status=? WHERE jid=? AND k=?",
                (status, jid, key))
            self.conn.execute(
                "INSERT INTO gr_events(jid,ts,kind) VALUES(?,?,?)",
                (jid, time.time(), f"RECEIPT:{status}"))

    def action_status(self, jid, key):
        with self.lock:
            row = self.conn.execute(
                "SELECT status FROM gr_intents WHERE jid=? AND k=?",
                (jid, key)).fetchone()
        return row[0] if row else None

    def cooldown(self, until=None):
        key = "cooldown"
        if until is None:
            return self.meta(key, 0)
        with self.tx():
            cur = self.meta(key, 0)
            new_val = max(cur, until)
            self.conn.execute(
                "INSERT OR REPLACE INTO gr_meta(k,v) VALUES(?,?)",
                (key, json.dumps(new_val)))
            return new_val
