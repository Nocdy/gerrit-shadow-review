"""shadow_review/__main__.py — CLI entry point for shadow review."""

import argparse
import json
import os
import stat
import sys
from urllib.parse import urlparse

from . import store
from . import policy
from . import source
from . import model


def _load_json_file(path):
    """Load and parse a JSON file with strict duplicate-key rejection.

    Returns None on any failure (missing file, bad JSON, duplicate keys).
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh, object_pairs_hook=_reject_duplicate_keys)
    except Exception:
        return None


def _reject_duplicate_keys(pairs):
    """object_pairs_hook that raises on duplicate keys."""
    seen = set()
    for key, _ in pairs:
        if key in seen:
            raise ValueError("duplicate key")
        seen.add(key)
    return dict(pairs)


def _normalize_hostname(hostname):
    """Normalize hostname: lowercase, strip trailing dots."""
    if hostname is None:
        return ""
    return hostname.lower().rstrip(".")


def _effective_port(parsed_url):
    """Return the effective port for an http(s) URL."""
    if parsed_url.port is not None:
        return parsed_url.port
    if parsed_url.scheme == "https":
        return 443
    return 80


def _validate_model_url(model_url, gerrit_url, snapshot_instance):
    """Validate model_url constraints.

    Returns (ok, error_category).
    error_category is a short stable string or None on success.

    Checks:
    - no whitespace or control characters in the raw URL
    - no backslash in the raw URL
    - scheme must be http or https
    - no credentials (user, password, or empty userinfo)
    - no fragment
    - no query string
    - hostname must be present
    - port must be valid and non-zero
    - path must end with /chat/completions
    - must not resolve to the same host:port as the Gerrit URL
    - must not contain /changes/ path segment (Gerrit API path)
    """
    # Reject whitespace and control characters in raw URL
    if not model_url or any(ord(c) <= 32 or ord(c) == 127 for c in model_url):
        return False, "invalid_url"

    # Reject backslash
    if "\\" in model_url:
        return False, "invalid_url"

    try:
        parsed = urlparse(model_url)
    except Exception:
        return False, "invalid_url"

    # Scheme check
    if parsed.scheme not in ("http", "https"):
        return False, "invalid_scheme"

    # No credentials (including empty userinfo like "http://@host")
    if "@" in (parsed.netloc or ""):
        return False, "credentials_in_url"
    if parsed.username is not None or parsed.password is not None:
        return False, "credentials_in_url"

    # No fragment
    if parsed.fragment:
        return False, "fragment_in_url"

    # No query string
    if parsed.query:
        return False, "query_in_url"

    # Hostname must be present
    if not parsed.hostname:
        return False, "invalid_url"

    # Port must be valid and non-zero
    if parsed.port is not None and parsed.port <= 0:
        return False, "invalid_port"

    # Path must end with /chat/completions
    path = parsed.path or ""
    if not path.endswith("/chat/completions"):
        return False, "invalid_path"

    # Check for Gerrit /changes/ path segment
    if "/changes/" in path:
        return False, "gerrit_path"

    # Compare with Gerrit URL if available
    if gerrit_url:
        try:
            gerrit_parsed = urlparse(gerrit_url)
            model_host = _normalize_hostname(parsed.hostname)
            gerrit_host = _normalize_hostname(gerrit_parsed.hostname)
            model_port = _effective_port(parsed)
            gerrit_port = _effective_port(gerrit_parsed)

            if model_host == gerrit_host and model_port == gerrit_port:
                return False, "same_as_gerrit"
        except Exception:
            return False, "invalid_url"

    return True, None


def _check_exempt(snapshot, args):
    """Return True when all three exempt flags are provided and match.

    All three must be present together (all-or-nothing).
    exempt_id must parse as a strict positive integer (not bool).
    Unknown identity never exempts.
    """
    if args.exempt_instance is None:
        return False
    if args.exempt_project is None:
        return False
    if args.exempt_id is None:
        return False
    try:
        exempt_id = int(args.exempt_id)
    except (ValueError, TypeError):
        return False
    # Reject bool (bool is subclass of int in Python)
    if isinstance(exempt_id, bool):
        return False
    if exempt_id <= 0:
        return False
    if (
        snapshot.get("instance") == args.exempt_instance
        and snapshot.get("project") == args.exempt_project
        and snapshot.get("uploader_id") == exempt_id
    ):
        return True
    return False


def _read_api_key_file(path):
    """Read an API key from a small regular file.

    Returns the key string (at most one trailing LF/CRLF removed).
    Raises ValueError on any invalid condition.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except (OSError, ValueError):
        raise ValueError("api_key_file_open_failed")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("api_key_file_not_regular")
        if st.st_size > 4098:
            raise ValueError("api_key_file_too_large")
        raw = b""
        while len(raw) < 4099:
            chunk = os.read(fd, 4099 - len(raw))
            if not chunk:
                break
            raw += chunk
    finally:
        os.close(fd)
    if len(raw) > 4098:
        raise ValueError("api_key_file_too_large")
    if len(raw) == 0:
        raise ValueError("api_key_file_empty")
    if raw.endswith(b"\r\n"):
        raw = raw[:-2]
    elif raw.endswith(b"\n"):
        raw = raw[:-1]
    if len(raw) == 0:
        raise ValueError("api_key_file_empty")
    if len(raw) > 4096:
        raise ValueError("api_key_file_too_large")
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        raise ValueError("api_key_file_non_ascii")
    for ch in text:
        if not (33 <= ord(ch) <= 126):
            raise ValueError("api_key_file_invalid_chars")
    return text


def _validate_run_args(args):
    """Validate mutual exclusivity and completeness of run arguments.

    Raises SystemExit(1) with a sanitised message on invalid input.
    """
    # Source: exactly one of --fixture or (--gerrit + --change)
    has_fixture = args.fixture is not None
    has_gerrit = args.gerrit is not None
    has_change = args.change is not None

    if has_fixture and (has_gerrit or has_change):
        print(
            json.dumps({"error": "Cannot use --fixture with --gerrit/--change"}),
            file=sys.stderr,
        )
        sys.exit(1)
    if not has_fixture and not has_gerrit:
        print(
            json.dumps({"error": "Must provide --fixture or --gerrit with --change"}),
            file=sys.stderr,
        )
        sys.exit(1)
    if has_gerrit and not has_change:
        print(
            json.dumps({"error": "--gerrit requires --change"}),
            file=sys.stderr,
        )
        sys.exit(1)
    if has_change and not has_gerrit:
        print(
            json.dumps({"error": "--change requires --gerrit"}),
            file=sys.stderr,
        )
        sys.exit(1)

    # Model: exactly one of --replay or (--model-url + --model-name)
    has_replay = args.replay is not None
    has_model_url = args.model_url is not None
    has_model_name = args.model_name is not None

    if has_replay and (has_model_url or has_model_name):
        print(
            json.dumps({"error": "Cannot use --replay with --model-url/--model-name"}),
            file=sys.stderr,
        )
        sys.exit(1)
    if not has_replay and not has_model_url:
        print(
            json.dumps({"error": "Must provide --replay or --model-url with --model-name"}),
            file=sys.stderr,
        )
        sys.exit(1)
    if has_model_url and not has_model_name:
        print(
            json.dumps({"error": "--model-url requires --model-name"}),
            file=sys.stderr,
        )
        sys.exit(1)
    if has_model_name and not has_model_url:
        print(
            json.dumps({"error": "--model-name requires --model-url"}),
            file=sys.stderr,
        )
        sys.exit(1)

    # API key validation
    has_api_key = args.api_key is not None
    has_api_key_file = args.api_key_file is not None

    if has_replay and (has_api_key or has_api_key_file):
        print(
            json.dumps({"error": "api_key_not_allowed_with_replay"}),
            file=sys.stderr,
        )
        sys.exit(1)

    # Validate and resolve API key exactly once before any DB claim
    resolved_api_key = None
    if has_api_key:
        if not args.api_key or args.api_key.strip() != args.api_key:
            print(
                json.dumps({"error": "api_key_invalid"}),
                file=sys.stderr,
            )
            sys.exit(1)
        if not all(33 <= ord(c) <= 126 for c in args.api_key):
            print(
                json.dumps({"error": "api_key_invalid"}),
                file=sys.stderr,
            )
            sys.exit(1)
        try:
            args.api_key.encode("ascii")
        except UnicodeEncodeError:
            print(
                json.dumps({"error": "api_key_invalid"}),
                file=sys.stderr,
            )
            sys.exit(1)
        if len(args.api_key) > 4096:
            print(
                json.dumps({"error": "api_key_invalid"}),
                file=sys.stderr,
            )
            sys.exit(1)
        resolved_api_key = args.api_key
    elif has_api_key_file:
        try:
            resolved_api_key = _read_api_key_file(args.api_key_file)
        except ValueError:
            print(
                json.dumps({"error": "api_key_file_invalid"}),
                file=sys.stderr,
            )
            sys.exit(1)

    # Exempt: all three or none
    exempt_flags = [args.exempt_instance, args.exempt_project, args.exempt_id]
    provided = [f is not None for f in exempt_flags]
    if any(provided) and not all(provided):
        print(
            json.dumps({"error": "Exempt flags must all be provided together"}),
            file=sys.stderr,
        )
        sys.exit(1)

    return resolved_api_key


def _cmd_run(args):
    """Execute the 'run' sub-command."""
    resolved_api_key = _validate_run_args(args)

    # --- Load snapshot ---
    if args.fixture is not None:
        snapshot = source.load_fixture(args.fixture)
    else:
        snapshot = source.load_gerrit(args.gerrit, args.change)

    # --- Validate model URL if live mode ---
    if args.model_url is not None:
        gerrit_url = args.gerrit if args.gerrit is not None else ""
        ok, error_cat = _validate_model_url(
            args.model_url, gerrit_url, snapshot.get("instance", "")
        )
        if not ok:
            print(
                json.dumps({"error": error_cat}),
                file=sys.stderr,
            )
            sys.exit(1)

    # --- Load CI evidence (optional; missing or corrupt → invalid) ---
    ci = _load_json_file(args.ci) if args.ci is not None else None

    # --- Resolve API key (already validated in _validate_run_args) ---
    api_key = resolved_api_key

    # --- Open database and claim task ---
    conn = store.open_db(args.db)
    task_id, should_run = store.claim(conn, snapshot)

    if not should_run:
        # Task already in terminal state — idempotent, no re-run.
        print(json.dumps({"task_id": task_id, "status": "done"}))
        conn.close()
        return

    # --- Exempt check (before any model interaction) ---
    if _check_exempt(snapshot, args):
        ci_ok = policy.ci_valid(snapshot, ci)
        result = {
            "verdict": None,
            "ci_ok": ci_ok,
            "findings": [],
            "reasons": [],
            "model_source": "exempt",
            "model_name": "",
        }
        store.finish(conn, task_id, "EXEMPT", result)
        print(json.dumps({"task_id": task_id, "status": "done"}))
        conn.close()
        return

    # --- Normal flow: model review ---
    model_source = ""
    model_name = ""
    report = None
    model_failed = False

    try:
        if args.replay is not None:
            model_source = "replay"
            report = model.review(snapshot, args.replay, None, None)
        else:
            model_source = "live"
            model_name = args.model_name or ""
            report = model.review(
                snapshot, None, args.model_url, model_name,
                api_key=api_key,
            )
    except Exception:
        model_failed = True

    # --- Always call policy.decide, even on model failure ---
    if model_failed or report is None:
        # Model unavailable or returned nothing usable.
        # Pass a synthetic report with complete=False so local rules
        # can still confirm HOLD-worthy violations.
        report = {"complete": False, "findings": []}

    decision = policy.decide(snapshot, report, ci)

    reasons = list(decision["reasons"])
    if model_failed or report.get("complete") is False:
        reasons.append("model_failed")

    result = {
        "verdict": decision["verdict"],
        "ci_ok": decision["ci_ok"],
        "findings": decision["findings"],
        "reasons": reasons,
        "model_source": model_source,
        "model_name": model_name,
    }
    store.finish(conn, task_id, "STANDARD", result)

    # --- Output: task_id and status only (blind) ---
    print(json.dumps({"task_id": task_id, "status": "done"}))
    conn.close()


def _cmd_human(args):
    """Execute the 'human' sub-command."""
    conn = store.open_db(args.db)
    store.lock_human(conn, args.task, args.verdict)
    conn.close()
    print(json.dumps({"task_id": args.task, "status": "done"}))


def _cmd_compare(args):
    """Execute the 'compare' sub-command."""
    conn = store.open_db(args.db)
    result = store.compare(conn, args.task)
    conn.close()
    print(json.dumps(result))


def main():
    """Parse arguments and dispatch to the appropriate sub-command."""
    parser = argparse.ArgumentParser(
        prog="shadow_review",
        description="Shadow review CLI",
    )
    sub = parser.add_subparsers(dest="command")

    # --- run ---
    run_p = sub.add_parser("run", help="Run a shadow review")
    run_p.add_argument("--db", required=True, help="SQLite database path")
    run_p.add_argument("--fixture", default=None, help="Fixture JSON file")
    run_p.add_argument("--gerrit", default=None, help="Gerrit base URL")
    run_p.add_argument("--change", type=int, default=None, help="Change number")
    run_p.add_argument("--ci", default=None, help="CI evidence JSON file")
    run_p.add_argument("--replay", default=None, help="Replay JSON file")
    run_p.add_argument("--model-url", default=None, help="Model endpoint URL")
    run_p.add_argument("--model-name", default=None, help="Model name")
    key_group = run_p.add_mutually_exclusive_group()
    key_group.add_argument(
        "--api-key", default=None, help=argparse.SUPPRESS
    )
    key_group.add_argument(
        "--api-key-file", default=None, help=argparse.SUPPRESS
    )
    run_p.add_argument(
        "--exempt-instance", default=None, help="Exempt instance name"
    )
    run_p.add_argument(
        "--exempt-project", default=None, help="Exempt project name"
    )
    run_p.add_argument(
        "--exempt-id", default=None, help="Exempt uploader ID"
    )

    # --- human ---
    human_p = sub.add_parser("human", help="Lock human verdict")
    human_p.add_argument("--db", required=True, help="SQLite database path")
    human_p.add_argument(
        "--task", required=True, type=int, help="Task ID"
    )
    human_p.add_argument(
        "--verdict",
        required=True,
        choices=["PASS", "HOLD", "ESCALATE"],
        help="Human verdict",
    )

    # --- compare ---
    compare_p = sub.add_parser("compare", help="Compare AI and human verdicts")
    compare_p.add_argument("--db", required=True, help="SQLite database path")
    compare_p.add_argument(
        "--task", required=True, type=int, help="Task ID"
    )

    try:
        args = parser.parse_args()
    except SystemExit as e:
        if e.code != 0:
            print(json.dumps({"error": "invalid_arguments"}), file=sys.stderr)
            sys.exit(1)
        raise

    if args.command is None:
        parser.print_help()
        sys.exit(1)

    try:
        if args.command == "run":
            _cmd_run(args)
        elif args.command == "human":
            _cmd_human(args)
        elif args.command == "compare":
            _cmd_compare(args)
    except SystemExit:
        raise
    except Exception:
        # Sanitised error: no stack trace, no internal details leaked.
        print(json.dumps({"error": "operation failed"}), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
