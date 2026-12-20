"""shadow_review/store.py — SQLite persistence for shadow review tasks."""

import json
import sqlite3

_TERMINAL = ("done", "superseded")
_ROUTES = ("STANDARD", "EXEMPT")
_HUMAN_VERDICTS = ("PASS", "HOLD", "ESCALATE")


def open_db(path):
    """Open (or create) the SQLite database and ensure the schema exists."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            task_id       INTEGER PRIMARY KEY AUTOINCREMENT,
            instance      TEXT    NOT NULL,
            project       TEXT    NOT NULL,
            change_num    INTEGER NOT NULL,
            patch_set     INTEGER NOT NULL,
            revision_sha  TEXT    NOT NULL,
            base_sha      TEXT    NOT NULL,
            status        TEXT    NOT NULL DEFAULT 'pending',
            route         TEXT,
            verdict       TEXT,
            ci_ok         INTEGER,
            findings      TEXT,
            reasons       TEXT,
            model_source  TEXT,
            model_name    TEXT,
            human_verdict TEXT,
            created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
            updated_at    TEXT    NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_task_key
        ON tasks (instance, project, change_num, patch_set)
    """)
    conn.commit()
    return conn


def claim(conn, snapshot):
    """Persist a pending task before the model call.

    Returns (task_id, should_run).

    * should_run is True when the caller must proceed with the model call.
    * If the same (instance, project, change) already has a row with the
      same patch_set and same revision_sha/base_sha in pending state,
      returns the existing task_id with should_run=True (restart recovery).
    * If the same patch_set exists in done state with identical SHAs,
      returns the existing task_id with should_run=False (idempotent replay).
    * If the same patch_set exists with different revision_sha or base_sha,
      raises ValueError (same patch number, different content).
    * If the new patch_set is lower than the current maximum, raises
      ValueError (stale version).
    * A new patch_set supersedes all earlier rows (status → 'superseded').
    """
    instance = snapshot["instance"]
    project = snapshot["project"]
    change = snapshot["change"]
    patch_set = snapshot["patch_set"]
    revision_sha = snapshot["revision_sha"]
    base_sha = snapshot["base_sha"]

    cur = conn.execute(
        "SELECT task_id, status, revision_sha, base_sha, patch_set "
        "FROM tasks "
        "WHERE instance=? AND project=? AND change_num=? "
        "ORDER BY patch_set DESC LIMIT 1",
        (instance, project, change),
    )
    row = cur.fetchone()

    if row is not None:
        (existing_id, existing_status, existing_rev,
         existing_base, existing_ps) = row

        if patch_set < existing_ps:
            raise ValueError(
                f"Stale patch_set {patch_set}; current maximum is "
                f"{existing_ps} for ({instance}, {project}, {change})."
            )

        if patch_set == existing_ps:
            if existing_rev != revision_sha or existing_base != base_sha:
                raise ValueError(
                    f"Patch_set {patch_set} already exists with different "
                    f"revision_sha or base_sha; content mismatch."
                )
            if existing_status == "pending":
                return (existing_id, True)
            if existing_status == "done":
                return (existing_id, False)
            raise ValueError(
                f"Task {existing_id} is in status '{existing_status}' "
                f"and cannot be re-claimed."
            )

        # patch_set > existing_ps: supersede all earlier rows.
        conn.execute(
            "UPDATE tasks SET status='superseded', "
            "updated_at=datetime('now') "
            "WHERE instance=? AND project=? AND change_num=? "
            "AND patch_set<=? AND status NOT IN ('superseded')",
            (instance, project, change, patch_set),
        )

    conn.execute(
        "INSERT INTO tasks "
        "(instance, project, change_num, patch_set, "
        " revision_sha, base_sha, status) "
        "VALUES (?, ?, ?, ?, ?, ?, 'pending')",
        (instance, project, change, patch_set, revision_sha, base_sha),
    )
    conn.commit()

    cur = conn.execute(
        "SELECT task_id FROM tasks "
        "WHERE instance=? AND project=? AND change_num=? "
        "AND patch_set=? AND status='pending'",
        (instance, project, change, patch_set),
    )
    task_id = cur.fetchone()[0]
    return (task_id, True)


def finish(conn, task_id, route, result):
    """Persist the model result for *task_id*.

    *result* is a dict with keys: verdict, ci_ok, findings, reasons,
    model_source, model_name.

    For EXEMPT routes the verdict is stored as NULL.

    Raises ValueError if route is invalid, or the task is not in 'pending'
    status (late result for an old or superseded task).
    """
    if route not in _ROUTES:
        raise ValueError(
            f"Invalid route '{route}'; must be one of {_ROUTES}."
        )

    cur = conn.execute(
        "SELECT status FROM tasks WHERE task_id=? AND status='pending'",
        (task_id,),
    )
    row = cur.fetchone()
    if row is None:
        raise ValueError(
            f"Task {task_id} not found or not in pending status; "
            f"cannot finish."
        )

    verdict = result.get("verdict")
    if route == "EXEMPT":
        verdict = None

    ci_ok = result.get("ci_ok")
    if ci_ok is not None:
        ci_ok = int(bool(ci_ok))

    findings = json.dumps(result.get("findings", []))
    reasons = json.dumps(result.get("reasons", []))
    model_source = result.get("model_source", "")
    model_name = result.get("model_name", "")

    cur = conn.execute(
        "UPDATE tasks SET "
        "route=?, verdict=?, ci_ok=?, findings=?, reasons=?, "
        "model_source=?, model_name=?, status='done', "
        "updated_at=datetime('now') "
        "WHERE task_id=? AND status='pending'",
        (route, verdict, ci_ok, findings, reasons,
         model_source, model_name, task_id),
    )
    if cur.rowcount != 1:
        raise ValueError(
            f"Task {task_id} was concurrently modified; finish failed."
        )
    conn.commit()


def lock_human(conn, task_id, verdict):
    """Atomically lock the first human verdict for *task_id*.

    *verdict* must be one of PASS, HOLD, ESCALATE.

    Raises ValueError if the task does not exist, is not in done status
    (or is a superseded task with a saved result), or already has a
    human verdict locked.
    """
    if verdict not in _HUMAN_VERDICTS:
        raise ValueError(
            f"Invalid human verdict '{verdict}'; "
            f"must be one of {_HUMAN_VERDICTS}."
        )

    cur = conn.execute(
        "UPDATE tasks SET human_verdict=?, updated_at=datetime('now') "
        "WHERE task_id=? "
        "AND (status='done' OR (status='superseded' AND route IS NOT NULL)) "
        "AND human_verdict IS NULL",
        (verdict, task_id),
    )
    if cur.rowcount != 1:
        conn.rollback()
        raise ValueError(
            f"Task {task_id} not found, not done (or superseded without "
            f"result), or already has a human verdict locked; cannot lock."
        )
    conn.commit()


def compare(conn, task_id):
    """Return a flat dict comparing AI and human verdicts for *task_id*.

    Raises ValueError if the task does not exist, is not done (or is a
    superseded task without a saved result), or the human verdict has not
    been locked yet (compare is refused before lock to avoid leaking
    information).
    """
    cur = conn.execute(
        "SELECT instance, project, change_num, patch_set, "
        "       revision_sha, base_sha, route, verdict, ci_ok, "
        "       findings, reasons, human_verdict, "
        "       model_source, model_name, status "
        "FROM tasks "
        "WHERE task_id=? "
        "AND (status='done' OR (status='superseded' AND route IS NOT NULL))",
        (task_id,),
    )
    row = cur.fetchone()
    if row is None:
        raise ValueError(
            f"Task {task_id} not found or not in done status "
            f"(or superseded without a saved result)."
        )

    (instance, project, change_num, patch_set,
     revision_sha, base_sha, route, verdict, ci_ok,
     findings_json, reasons_json, human_verdict,
     model_source, model_name, status) = row

    if human_verdict is None:
        raise ValueError(
            f"Task {task_id} has no locked human verdict; "
            f"cannot compare before lock_human."
        )

    superseded = (status == "superseded")

    findings = json.loads(findings_json) if findings_json else []
    reasons = json.loads(reasons_json) if reasons_json else []

    # Determine agreement.
    if route == "EXEMPT":
        agreement = None
    else:
        agreement = (verdict == human_verdict)

    # would_submit: CI valid AND (PASS or EXEMPT).
    # Superseded tasks are never current-eligible.
    ci_valid = bool(ci_ok)
    if superseded:
        would_submit = False
    elif route == "EXEMPT":
        would_submit = ci_valid
    else:
        would_submit = ci_valid and (verdict == "PASS")

    return {
        "task_id": task_id,
        "instance": instance,
        "project": project,
        "change": change_num,
        "patch_set": patch_set,
        "revision_sha": revision_sha,
        "base_sha": base_sha,
        "route": route,
        "verdict": verdict,
        "ci_ok": bool(ci_ok),
        "human_verdict": human_verdict,
        "agreement": agreement,
        "would_submit": would_submit,
        "superseded": superseded,
        "findings": findings,
        "reasons": reasons,
        "model_source": model_source,
        "model_name": model_name,
    }
