# shadow_review/context_walk.py
import collections

_PRIORITY = {'call:': 0, 'sql:': 1, 'bean:': 2}


def _sort_key(name):
    for prefix, rank in _PRIORITY.items():
        if name.startswith(prefix):
            return (rank, name)
    return (3, name)


def walk(conn, seeds, depth_limit, nodes_limit):
    """BFS graph traversal over nodes/defs/refs tables.

    Returns (visits, reasons) where visits is a list of
    (node_id, via, direction, depth) tuples and reasons is a
    sorted list of short diagnostic strings.
    """
    visits = []
    reasons = []
    seen = set()
    queue = collections.deque()

    for sid in seeds:
        if sid not in seen:
            seen.add(sid)
            queue.append((sid, '', 'self', 0))

    while queue:
        if len(visits) >= nodes_limit:
            reasons.append('truncated')
            break

        node_id, via, direction, depth = queue.popleft()

        row = conn.execute(
            'SELECT path, uncertain FROM nodes WHERE id = ?', (node_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f'node {node_id} not found')

        visits.append((node_id, via, direction, depth))

        if row[1] != 0:
            reasons.append('dynamic')

        # --- Forward: refs of current node -> defs (callee) ---
        ref_rows = conn.execute(
            'SELECT name FROM refs WHERE node = ? ORDER BY name LIMIT 33',
            (node_id,),
        ).fetchall()

        if len(ref_rows) > 32:
            reasons.append('truncated')

        for ref_row in sorted(ref_rows[:33], key=lambda r: _sort_key(r[0]))[:32]:
            ref_name = ref_row[0]
            def_rows = conn.execute(
                'SELECT node FROM defs WHERE name = ? ORDER BY node LIMIT 33',
                (ref_name,),
            ).fetchall()

            if not def_rows:
                reasons.append('unresolved')
            elif len(def_rows) > 1:
                reasons.append('ambiguous')

            if len(def_rows) > 32:
                reasons.append('truncated')

            for def_row in def_rows[:32]:
                target = def_row[0]
                if target in seen:
                    continue
                if depth >= depth_limit:
                    reasons.append('depth_limit')
                    continue
                seen.add(target)
                queue.append((target, ref_name, 'callee', depth + 1))

        # --- Reverse: defs of current node -> refs (caller) ---
        def_name_rows = conn.execute(
            'SELECT name FROM defs WHERE node = ? ORDER BY name LIMIT 33',
            (node_id,),
        ).fetchall()

        if len(def_name_rows) > 32:
            reasons.append('truncated')

        for def_name_row in sorted(def_name_rows[:33], key=lambda r: _sort_key(r[0]))[:32]:
            def_name = def_name_row[0]
            caller_rows = conn.execute(
                'SELECT node FROM refs WHERE name = ? ORDER BY node LIMIT 33',
                (def_name,),
            ).fetchall()

            if len(caller_rows) > 32:
                reasons.append('truncated')

            for caller_row in caller_rows[:32]:
                target = caller_row[0]
                if target in seen:
                    continue
                if def_name.startswith('type:'):
                    target_row = conn.execute(
                        'SELECT path FROM nodes WHERE id = ?', (target,)
                    ).fetchone()
                    if target_row and target_row[0] == row[0]:
                        continue
                if depth >= depth_limit:
                    reasons.append('depth_limit')
                    continue
                seen.add(target)
                queue.append((target, def_name, 'caller', depth + 1))

    reasons = sorted(set(reasons))

    return visits, reasons
