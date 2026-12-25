"""shadow_review/context_graph.py — resolve(cfg, snap, groups) -> (contexts, reasons)."""
import hashlib
import json
import re
import sqlite3
from pathlib import Path

from .context_walk import walk
from . import compact

_SHA_RE = re.compile(r'^[0-9a-f]{40}$')
_SENSITIVE = re.compile(
    r'token|bearer|pwd|passphrase|authkey|apikey|private_key|api-key|client_secret|password|passwd|private\s*key|BEGIN[^-]{0,40}PRIVATE\s+KEY|apiKey|api_key|access_token|secret|authorization|credential|[-_]key|api[-_]?key|auth[-_]?key',
    re.IGNORECASE)
_MAX_BODY = 1024 * 1024
_MAX_LINES = 12


def _connect(ctx_dir, rev):
    p = Path(ctx_dir) / f'{rev}.sqlite'
    if p.is_symlink() or not p.is_file():
        raise ValueError(f'not a regular file: {p}')
    uri = p.as_uri() + '?mode=ro&immutable=1'
    conn = sqlite3.connect(uri, uri=True)
    conn.execute('PRAGMA query_only=ON')
    conn.execute('PRAGMA trusted_schema=OFF')
    return conn


def _check_meta(conn, project, rev):
    meta = dict(conn.execute('SELECT key, value FROM meta').fetchall())
    if meta.get('format') != 'ctx1':
        raise ValueError('bad format')
    if meta.get('project') != project:
        raise ValueError('project mismatch')
    if meta.get('revision') != rev:
        raise ValueError('revision mismatch')


def _load_files(conn, paths):
    """Read files table; recompute SHA-256 for every path (changed or not)."""
    cache = {}
    for path in paths:
        row = conn.execute(
            'SELECT body, digest FROM files WHERE path=?', (path,)).fetchone()
        if row is None:
            continue
        body, digest = row
        if len(body.encode('utf-8')) > _MAX_BODY:
            raise ValueError(f'body exceeds 1 MiB: {path}')
        if digest != hashlib.sha256(body.encode('utf-8')).hexdigest():
            raise ValueError(f'digest mismatch: {path}')
        cache[path] = body.split('\n')
    return cache


def _validate_lines(snap_lines, cache):
    """Check every {line_str: text} in snap['lines'] against 1-based source."""
    for path, line_map in snap_lines.items():
        lines = cache.get(path)
        if lines is None:
            raise ValueError(f'no source for {path}')
        for ln_str, expected in line_map.items():
            idx = int(ln_str)
            if idx < 1 or idx > len(lines) or lines[idx - 1] != expected:
                raise ValueError(f'line mismatch {path}:{ln_str}')


def _find_node(conn, path, line):
    return conn.execute(
        'SELECT id, path, start, end, symbol FROM nodes '
        'WHERE path=? AND start<=? AND end>=? '
        'ORDER BY end-start, '
        'EXISTS(SELECT 1 FROM defs WHERE defs.node=nodes.id AND (defs.name LIKE \'call:%\' OR defs.name LIKE \'decl:%\')) DESC, '
        'id LIMIT 1', (path, line, line)).fetchone()


def _window(lines, start, end, first_change):
    """Return (start, end, truncated) capped at _MAX_LINES."""
    if end - start + 1 <= _MAX_LINES:
        return start, end, False
    lo = max(start, first_change - _MAX_LINES + 1)
    hi = lo + _MAX_LINES - 1
    if hi > end:
        hi = end
        lo = max(start, hi - _MAX_LINES + 1)
    return lo, hi, True


def resolve(cfg, snap, groups):
    project = cfg['project']
    if not project:
        raise ValueError('empty project')
    if project != snap.get('project'):
        raise ValueError('project mismatch')
    rev = snap['revision_sha']
    if not _SHA_RE.fullmatch(rev):
        raise ValueError('invalid revision_sha')

    conn = _connect(cfg['context_dir'], rev)
    try:
        _check_meta(conn, project, rev)

        all_paths = sorted(snap.get('lines', {}).keys())
        cache = _load_files(conn, all_paths)
        _validate_lines(snap.get('lines', {}), cache)

        reasons = []
        contexts = []

        for group in groups:
            group_lines = {p: snap['lines'][p] for p in group if p in snap.get('lines', {})}

            # Step 1: collect integer node IDs as seeds
            seeds = set()
            for path in group_lines:
                for ln_str in group_lines[path]:
                    line = int(ln_str)
                    node = _find_node(conn, path, line)
                    if node is None:
                        reasons.append('no_anchor')
                    else:
                        seeds.add(node[0])

            # Step 2: walk from seeds
            visits, issues = walk(conn, sorted(seeds),
                                  cfg.get('context_depth', 4),
                                  cfg.get('context_nodes', 8))
            reasons.extend(issues)

            # Step 3: build group context from visits
            group_ctx = []
            group_bytes = cfg.get('context_bytes', 4096)
            batch_bytes = cfg.get('batch_bytes', 8192)

            for nid, via, direction, depth in visits:
                row = conn.execute(
                    'SELECT path, start, end, symbol FROM nodes WHERE id=?',
                    (nid,)).fetchone()
                if row is None:
                    raise ValueError(f'node {nid} not found')
                npath, nstart, nend, nsym = row

                if npath not in cache:
                    cache.update(_load_files(conn, [npath]))

                src_lines = cache.get(npath)
                if src_lines is None:
                    raise ValueError(f'no source for {npath}')
                if not (1 <= nstart <= nend <= len(src_lines)):
                    raise ValueError(f'invalid node range {npath}:{nstart}-{nend}')

                # sensitive check on path and symbol
                if _SENSITIVE.search(nsym or '') or _SENSITIVE.search(npath) or _SENSITIVE.search(via or ''):
                    reasons.append('sensitive')
                    continue

                # find first changed line in this group for this path
                first_change = nstart
                if npath in group_lines:
                    changed = [int(ln) for ln in group_lines[npath]
                               if nstart <= int(ln) <= nend]
                    if changed:
                        first_change = min(changed)

                w_start, w_end, trunc = _window(src_lines, nstart, nend, first_change)
                if trunc:
                    reasons.append('truncated')

                text = '\n'.join(src_lines[w_start - 1:w_end])

                if len(text) > group_bytes:
                    reasons.append('truncated')
                    continue

                # sensitive check on text
                if _SENSITIVE.search(text):
                    reasons.append('sensitive')
                    continue

                entry = {
                    'path': npath,
                    'start': w_start,
                    'end': w_end,
                    'symbol': nsym,
                    'via': via,
                    'direction': direction,
                    'depth': depth,
                    'text': text,
                }

                # context_bytes check
                candidate = group_ctx + [entry]
                if len(json.dumps(candidate, ensure_ascii=False, separators=(',', ':'))
                       .encode('utf-8')) > group_bytes:
                    reasons.append('truncated')
                    continue

                # batch_bytes check
                packed = compact.user(
                    {'lines': group_lines, 'context': candidate})
                if len(packed.encode('utf-8')) > batch_bytes:
                    reasons.append('truncated')
                    continue

                group_ctx.append(entry)

            contexts.append(group_ctx)

        return contexts, sorted(set(reasons))
    finally:
        conn.close()
