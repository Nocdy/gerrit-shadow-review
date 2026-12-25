"""shadow_review/data_symbols.py — XML/SQL data symbol scanner."""
import os
import re
from xml.parsers import expat

def scan(path: str, text: str) -> list[dict]:
    """Scan XML or SQL and return symbol nodes."""
    if path.endswith('.sql'):
        return _scan_sql(path, text)
    return _scan_xml(text)

def _scan_xml(text: str) -> list[dict]:
    """Parse XML with expat, extract MyBatis/Spring symbols."""
    nodes: dict[tuple, dict] = {}
    p = expat.ParserCreate()
    # Block external entities and DTD loading
    def _ext(*args): raise ValueError('entity')
    p.ExternalEntityRefHandler = _ext
    def _unent(*args):
        raise ValueError('entity')
    p.EntityDeclHandler = _unent
    # State
    ns = ''  # MyBatis mapper namespace
    in_stmt = False
    stmt_id = ''
    stmt_start = 0
    stmt_unc = False
    stmt_defs: set[str] = set()
    stmt_refs: set[str] = set()
    stmt_parts: list[str] = []
    bean_id = ''
    bean_start = 0
    bean_defs: set[str] = set()
    bean_refs: set[str] = set()
    bean_unc = False
    bean_names: list[str] = []

    def _flush_stmt():
        nonlocal in_stmt, stmt_id
        if in_stmt and stmt_id:
            joined = ''.join(stmt_parts)
            for m in re.finditer(r'\b(?:from|join|update|into)\s+[`"\[]?([\w.]+)', joined.lower()):
                stmt_refs.add(f'sql:{m.group(1).lower()}')
            key = (stmt_start, stmt_id)
            nodes[key] = {
                'symbol': stmt_id, 'start': stmt_start, 'end': p.CurrentLineNumber,
                'defs': sorted(stmt_defs), 'refs': sorted(stmt_refs), 'uncertain': stmt_unc,
            }
        in_stmt = False; stmt_id = ''; stmt_parts.clear()

    def _flush_bean():
        nonlocal bean_id, bean_defs, bean_refs, bean_names, bean_unc
        if bean_id:
            key = (bean_start, bean_id)
            all_defs = sorted(bean_defs)
            nodes[key] = {
                'symbol': bean_id, 'start': bean_start, 'end': p.CurrentLineNumber,
                'defs': all_defs, 'refs': sorted(bean_refs), 'uncertain': bean_unc,
            }
        bean_id = ''; bean_defs = set(); bean_refs = set(); bean_names = []; bean_unc = False

    def _on_start(name, attrs):
        nonlocal ns, in_stmt, stmt_id, stmt_start, stmt_unc, stmt_defs, stmt_refs
        nonlocal bean_id, bean_start, bean_defs, bean_refs, bean_unc, bean_names
        name = name.rsplit(':', 1)[-1]
        ln = p.CurrentLineNumber
        if name == 'mapper':
            ns = attrs.get('namespace', '')
        elif name in ('select', 'update', 'insert', 'delete', 'sql', 'resultMap'):
            _flush_stmt()
            in_stmt = True; stmt_start = ln
            stmt_id = attrs.get('id', ''); stmt_unc = False
            stmt_defs = set(); stmt_refs = set()
            if ns and stmt_id:
                stmt_defs.add(f'call:{ns}.{stmt_id}')
            elif stmt_id:
                stmt_defs.add(f'call:{stmt_id}')
            rid = attrs.get('resultMap', '')
            if rid:
                fk = f'{ns}.{rid}' if ns and '.' not in rid else rid
                stmt_refs.add(f'call:{fk}')
        elif name == 'include':
            refid = attrs.get('refid', '')
            if refid:
                fk = f'{ns}.{refid}' if ns and '.' not in refid else refid
                stmt_refs.add(f'call:{fk}')
        elif name == 'bean':
            _flush_bean()
            bean_id = attrs.get('id', '') or attrs.get('name', '').split(',')[0].strip(); bean_start = ln
            bean_defs = set(); bean_refs = set(); bean_names = []; bean_unc = False
            cls = attrs.get('class', '')
            if cls: bean_refs.add(f'type:{cls}')
            if bean_id: bean_defs.add(f'bean:{bean_id}')
            nm = attrs.get('name', '')
            if nm:
                for a in nm.split(','):
                    a = a.strip()
                    if a: bean_names.append(a); bean_defs.add(f'bean:{a}')
        elif name == 'ref':
            bid = attrs.get('bean', '') or attrs.get('local', '')
            if bid: bean_refs.add(f'bean:{bid}')
        elif name == 'import':
            res = attrs.get('resource', '')
            if res: bean_refs.add(f'resource:{res.removeprefix("classpath:").lstrip("/")}')
        elif name == 'property' or name == 'constructor-arg':
            ref = attrs.get('ref', '')
            if ref: bean_refs.add(f'bean:{ref}')
            val = attrs.get('value', '')
            if val and val.endswith('.sql'): bean_refs.add(f'resource:{val.removeprefix("classpath:").lstrip("/")}')
        # p:xxx-ref namespace attributes
        for k, v in attrs.items():
            if k.endswith('-ref'):
                bean_refs.add(f'bean:{v}')
            elif k.startswith('p:') and v.endswith('.sql'):
                bean_refs.add(f'resource:{v.removeprefix("classpath:").lstrip("/")}')
        if any('${' in v for v in attrs.values()):
            if bean_id: bean_unc = True
            if in_stmt: stmt_unc = True

    def _on_end(name):
        name = name.rsplit(':', 1)[-1]
        nonlocal in_stmt, bean_id
        if name in ('select', 'update', 'insert', 'delete', 'sql', 'resultMap'):
            _flush_stmt()
        elif name == 'bean':
            _flush_bean()

    def _on_char(data):
        nonlocal stmt_unc, bean_unc
        if not in_stmt and not bean_id:
            return
        if in_stmt:
            stmt_parts.append(data)
        if '${' in data:
            stmt_unc = True
        # Check bean refs in text (e.g. classpath resource)
        if bean_id:
            for m in re.finditer(r'classpath:\S+\.sql', data):
                bean_refs.add(f'resource:{m.group(0).removeprefix("classpath:").lstrip("/")}')

    p.StartElementHandler = _on_start
    p.EndElementHandler = _on_end
    p.CharacterDataHandler = _on_char
    try:
        p.Parse(text, True)
    except expat.error as e:
        raise ValueError(str(e)) from e
    _flush_stmt(); _flush_bean()
    return list(nodes.values())

def _scan_sql(path: str, text: str) -> list[dict]:
    """Parse SQL file, extract table definitions and references."""
    resource_path = path.split('src/main/resources/', 1)[1] if 'src/main/resources/' in path else path
    nodes: list[dict] = []
    lines = text.split('\n')
    stmts: list[tuple[int, int, str]] = []  # (start_line, end_line, sql)
    cur: list[str] = []
    cur_start = 1
    in_comment = False
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if not cur:
            cur_start = i
        # Skip SQL line comments
        if stripped.startswith('--') or stripped.startswith('#'):
            continue
        if '/*' in stripped:
            in_comment = True
        if in_comment:
            if '*/' in stripped:
                in_comment = False
            continue
        cur.append(line)
        if stripped.endswith(';'):
            stmts.append((cur_start, i, '\n'.join(cur)))
            cur = []
    if cur:
        stmts.append((cur_start, len(lines), '\n'.join(cur)))

    for start, end, sql in stmts:
        defs: set[str] = set()
        refs: set[str] = set()
        unc = False
        # Remove string literals to avoid false matches
        clean = re.sub(r"'[^']*'", "''", sql)
        clean = re.sub(r'"[^"]*"', '""', clean)
        upper = clean.upper()
        # CREATE TABLE
        m = re.search(r'\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`"\[]?([\w.]+)', clean, re.I)
        if m:
            defs.add(f'sql:{m.group(1).lower()}')
            defs.add(f'resource:{resource_path}')
        # ALTER TABLE
        m = re.search(r'\bALTER\s+TABLE\s+[`"\[]?([\w.]+)', clean, re.I)
        if m:
            defs.add(f'sql:{m.group(1).lower()}')
            defs.add(f'resource:{resource_path}')
        # DML references: FROM, JOIN, UPDATE, INTO
        for tm in re.finditer(r'\b(?:FROM|JOIN|UPDATE|INTO)\s+[`"\[]?(\w[\w.]*)', clean, re.I):
            refs.add(f'sql:{tm.group(1).lower()}')
        # Dynamic markers
        if '${' in sql:
            unc = True
        if not defs and not refs:
            continue
        defs.add(f'resource:{resource_path}')
        nodes.append({
            'symbol': f'stmt_{start}', 'start': start, 'end': end,
            'defs': sorted(defs), 'refs': sorted(refs), 'uncertain': unc,
        })
    return nodes
