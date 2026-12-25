"""CI offline context index builder."""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import java_symbols, data_symbols

_REVISION_RE = re.compile(r"^[0-9a-f]{40}$")
_SUFFIXES = (".java", ".xml", ".sql")
_EXCLUDES = {".git", "target", "build", "vendor", "node_modules", ".gradle"}
_MAX_FILES = 50000
_MAX_FILE_SIZE = 1 * 1024 * 1024  # 1 MiB
_MAX_TOTAL_SIZE = 256 * 1024 * 1024  # 256 MiB

_GIT_ENV = {
    "PATH": os.environ.get("PATH", ""),
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_ALLOW_PROTOCOL": "",
    "GIT_TERMINAL_PROMPT": "0",
}


def _git(*args: str, repo: str) -> subprocess.CompletedProcess[bytes]:
    """Run a git command with restricted environment."""
    cmd = ["git", "--no-replace-objects", "-C", repo, *args]
    return subprocess.run(
        cmd,
        env=_GIT_ENV,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
    )


def _validate_revision(revision: str) -> None:
    if not _REVISION_RE.fullmatch(revision):
        raise ValueError(f"Invalid revision SHA: {revision}")


def _validate_path(path: str) -> bool:
    """Check if path is valid and should be processed."""
    if ".." in path or "\x00" in path:
        return False
    parts = Path(path).parts
    if any(p in _EXCLUDES for p in parts):
        return False
    if not path.endswith(_SUFFIXES):
        return False
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _verify_commit(repo: str, revision: str) -> None:
    """Verify commit exists and is a valid commit object."""
    result = _git("cat-file", "-t", revision, repo=repo)
    if result.returncode != 0:
        raise ValueError(f"Revision not found: {revision}")
    obj_type = result.stdout.decode("utf-8", errors="strict").strip()
    if obj_type != "commit":
        raise ValueError(f"Not a commit object: {revision}")


def _list_files(repo: str, revision: str) -> list[tuple[str, int]]:
    """List files in commit with sizes using ls-tree -r -z -l."""
    result = _git("ls-tree", "-r", "-z", "-l", revision, repo=repo)
    if result.returncode != 0:
        raise RuntimeError(f"ls-tree failed: {result.stderr.decode()}")

    entries: list[tuple[str, int]] = []
    raw = result.stdout
    # Parse null-separated entries: <mode> <type> <sha> <size>\t<path>\0
    parts = raw.split(b"\x00")
    for part in parts:
        if not part:
            continue
        try:
            text = part.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise RuntimeError("Non-UTF8 filename in ls-tree output")
        # Format: mode type sha size\tpath
        tab_idx = text.find("\t")
        if tab_idx < 0:
            continue
        meta = text[:tab_idx]
        path = text[tab_idx + 1:]
        fields = meta.split()
        if len(fields) < 4:
            continue
        mode, obj_type, sha, size_str = fields[0], fields[1], fields[2], fields[3]
        if obj_type != "blob":
            continue
        if mode == "120000":  # symlink
            continue
        try:
            size = int(size_str)
        except ValueError:
            continue
        if not _validate_path(path):
            continue
        if size > _MAX_FILE_SIZE:
            raise RuntimeError(f"File too large: {size}")
        entries.append((path, size))

    if len(entries) > _MAX_FILES:
        raise RuntimeError(f"Too many files: {len(entries)} > {_MAX_FILES}")

    total_size = sum(s for _, s in entries)
    if total_size > _MAX_TOTAL_SIZE:
        raise RuntimeError(f"Total size exceeds limit: {total_size}")

    return entries


def _read_blobs_batch(repo: str, oids: list[str]) -> dict[str, bytes]:
    """Read multiple blobs using git cat-file --batch."""
    blobs: dict[str, bytes] = {}
    if not oids:
        return blobs

    proc = subprocess.Popen(
        ["git", "--no-replace-objects", "-C", repo, "cat-file", "--batch"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=_GIT_ENV,
    )

    try:
        for oid in oids:
            # Write OID and flush
            proc.stdin.write(oid.encode("ascii") + b"\n")
            proc.stdin.flush()

            # Read header line: <oid> <type> <size>
            header_line = proc.stdout.readline()
            if not header_line:
                raise RuntimeError(f"Unexpected EOF reading blob {oid}")

            header = header_line.decode("ascii", errors="strict").strip()
            if "missing" in header:
                raise RuntimeError(f"Blob missing: {oid}")

            parts = header.split()
            if len(parts) != 3:
                raise RuntimeError(f"Invalid header: {header}")

            actual_oid, obj_type, size_str = parts
            if actual_oid != oid:
                raise RuntimeError(f"OID mismatch: expected {oid}, got {actual_oid}")
            if obj_type != "blob":
                raise RuntimeError(f"Expected blob, got {obj_type}")

            size = int(size_str)
            if size > _MAX_FILE_SIZE:
                raise RuntimeError(f"File too large: {size}")

            # Read content
            content = proc.stdout.read(size)
            if len(content) != size:
                raise RuntimeError(f"Incomplete read for {oid}")

            # Read trailing newline
            trailing = proc.stdout.read(1)
            if trailing != b"\n":
                raise RuntimeError(f"Missing trailing newline for {oid}")

            blobs[oid] = content

    finally:
        proc.stdin.close()
        proc.stdout.close()
        proc.stderr.close()
        proc.wait()

    return blobs


def _scan_file(path: str, content: bytes) -> list[dict[str, Any]]:
    """Scan file content for symbols using appropriate parser."""
    text = content.decode("utf-8", errors="strict")
    if path.endswith(".java"):
        return java_symbols.scan(path, text)
    elif path.endswith(".xml") or path.endswith(".sql"):
        return data_symbols.scan(path, text)
    return []


def _build_index(
    repo: str,
    project: str,
    revision: str,
    out: str,
) -> str:
    """Build the context index database."""
    _validate_revision(revision)

    # Verify commit
    _verify_commit(repo, revision)

    # List files
    entries = _list_files(repo, revision)
    if not entries:
        raise RuntimeError("No valid files found in commit")

    # Get OIDs for batch reading
    # We need to get OIDs from ls-tree, but we only have paths and sizes
    # Let's re-run ls-tree to get OIDs
    result = _git("ls-tree", "-r", "-z", revision, repo=repo)
    if result.returncode != 0:
        raise RuntimeError("Failed to get OIDs")

    oid_map: dict[str, str] = {}
    for part in result.stdout.split(b"\x00"):
        if not part:
            continue
        try:
            text = part.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            continue
        tab_idx = text.find("\t")
        if tab_idx < 0:
            continue
        meta = text[:tab_idx]
        path = text[tab_idx + 1:]
        fields = meta.split()
        if len(fields) < 3:
            continue
        mode, obj_type, sha = fields[0], fields[1], fields[2]
        if obj_type != "blob" or mode == "120000":
            continue
        if not _validate_path(path):
            continue
        oid_map[path] = sha

    # Read blobs in batch
    oids = list(oid_map.values())
    blobs = _read_blobs_batch(repo, oids)

    # Create output directory
    out_path = Path(out)
    out_path.mkdir(parents=True, exist_ok=True)

    # Create temp file for atomic write
    fd, tmp_path = tempfile.mkstemp(
        dir=out_path,
        prefix=f".{revision}.",
        suffix=".sqlite.tmp",
    )
    os.close(fd)

    try:
        # Build database
        db_path = Path(tmp_path)
        conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA synchronous=FULL")

        # Create tables
        conn.executescript("""
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE files (path TEXT PRIMARY KEY, body TEXT, digest TEXT);
            CREATE TABLE nodes (
                id INTEGER PRIMARY KEY,
                path TEXT,
                start INTEGER,
                end INTEGER,
                symbol TEXT,
                uncertain INTEGER
            );
            CREATE TABLE defs (name TEXT, node INTEGER);
            CREATE TABLE refs (name TEXT, node INTEGER);
        """)

        # Insert meta
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            ("format", "ctx1"),
        )
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            ("project", project),
        )
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            ("revision", revision),
        )

        # Process files
        for path, size in entries:
            oid = oid_map.get(path)
            if not oid:
                continue
            content = blobs.get(oid)
            if content is None:
                continue

            # Validate size
            if len(content) > _MAX_FILE_SIZE:
                raise RuntimeError(f"File too large: {path}")

            # Reject NUL bytes
            if b"\x00" in content:
                raise RuntimeError(f"File contains NUL bytes: {path}")

            # Compute digest
            digest = hashlib.sha256(content).hexdigest()

            # Insert file
            text = content.decode("utf-8", errors="strict")
            conn.execute(
                "INSERT INTO files (path, body, digest) VALUES (?, ?, ?)",
                (path, text, digest),
            )

            # Scan for symbols
            try:
                nodes = _scan_file(path, content)
            except Exception as e:
                raise RuntimeError(f"Failed to scan {path}: {e}")

            # Insert nodes
            line_count = text.count("\n") + 1
            for node in nodes:
                symbol = node.get("symbol", "")
                start = node.get("start", 0)
                end = node.get("end", 0)
                if not (1 <= start <= end <= line_count):
                    raise RuntimeError(f"Invalid node range {start}-{end} in {path} (lines: {line_count})")
                uncertain = 1 if node.get("uncertain") else 0

                cursor = conn.execute(
                    "INSERT INTO nodes (path, start, end, symbol, uncertain) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (path, start, end, symbol, uncertain),
                )
                node_id = cursor.lastrowid

                # Insert defs
                for def_name in node.get("defs", []):
                    conn.execute(
                        "INSERT INTO defs (name, node) VALUES (?, ?)",
                        (def_name, node_id),
                    )

                # Insert refs
                for ref_name in node.get("refs", []):
                    conn.execute(
                        "INSERT INTO refs (name, node) VALUES (?, ?)",
                        (ref_name, node_id),
                    )

        # Create indexes
        conn.executescript("""
            CREATE INDEX idx_nodes_path_start_end ON nodes(path, start, end);
            CREATE INDEX idx_defs_name_node ON defs(name, node);
            CREATE INDEX idx_defs_node_name ON defs(node, name);
            CREATE INDEX idx_refs_name_node ON refs(name, node);
            CREATE INDEX idx_refs_node_name ON refs(node, name);
        """)

        conn.commit()
        conn.close()

        # Atomic publish
        final_path = out_path / f"{revision}.sqlite"
        os.replace(tmp_path, final_path)

        # Set permissions
        os.chmod(final_path, 0o600)

        return str(final_path)

    except Exception:
        # Clean up temp file on error
        try:
            conn.close()
        except Exception:
            pass
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def build(repo: str, project: str, revision: str, out: str) -> str:
    """Build context index for a specific revision."""
    return _build_index(repo, project, revision, out)


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Build CI offline context index"
    )
    parser.add_argument("--repo", required=True, help="Git repository path")
    parser.add_argument("--project", required=True, help="Project name")
    parser.add_argument("--revision", required=True, help="Commit SHA (40 hex chars)")
    parser.add_argument("--out", required=True, help="Output directory")

    args = parser.parse_args()

    try:
        result = build(args.repo, args.project, args.revision, args.out)
        print(f"Index built: {result}")
    except Exception:
        print("Index build failed", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
