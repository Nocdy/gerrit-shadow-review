import re
from bisect import bisect_right

def _strip(text):
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        if text.startswith('//', i):
            while i < n and text[i] != '\n':
                out[i] = ' '; i += 1
        elif text.startswith('/*', i):
            while i < n and not text.startswith('*/', i):
                if text[i] not in '\n': out[i] = ' '
                i += 1
            if i < n: out[i] = out[i+1] = ' '; i += 2
        elif text[i] in '"\'':
            q = text[i]; out[i] = ' '; i += 1
            while i < n and text[i] != q:
                if text[i] == '\\':
                    out[i] = ' '
                    if i + 1 < n and text[i + 1] != '\n': out[i + 1] = ' '
                    i += 2
                else:
                    if text[i] != '\n': out[i] = ' '
                    i += 1
            if i < n: out[i] = ' '; i += 1
        else: i += 1
    return ''.join(out)

def _lines(text):
    starts = [0]
    for i, c in enumerate(text):
        if c == '\n': starts.append(i + 1)
    return starts

def _ln(starts, pos):
    return bisect_right(starts, pos)

def _resolve(name, imports, pkg):
    if name in imports: return imports[name]
    if '.' in name: return name
    return pkg + '.' + name if pkg else name

def _simple(fqn):
    return fqn.rsplit('.', 1)[-1] if '.' in fqn else fqn

def _lower(s):
    return s[0].lower() + s[1:] if s else s

def _find_matching(text, start, open_c='{', close_c='}'):
    depth = 0
    for i in range(start, len(text)):
        if text[i] == open_c: depth += 1
        elif text[i] == close_c:
            depth -= 1
            if depth == 0: return i
    return -1

def _find_semicolon(text, start):
    for i in range(start, len(text)):
        if text[i] == ';': return i
    return -1

def _extract_annotation_value(text, pos):
    m = re.search(r'\(\s*"([^"]+)"\s*\)', text[pos:pos+200])
    return m.group(1) if m else None

def _find_annotations(text, start, end):
    annos = []
    for m in re.finditer(r'@(\w+)', text[start:end]):
        annos.append((m.group(1), m.start()))
    return annos

def _get_method_params(text, start):
    depth = 0
    for i in range(start, len(text)):
        if text[i] == '(': depth += 1
        elif text[i] == ')':
            depth -= 1
            if depth == 0: return text[start:i+1]
    return ''

def _parse_field_types(text, start, end, imports, pkg):
    fields = {}
    for m in re.finditer(r'(?:private|protected|public)?\s*(\w+(?:<[^>]+>)?)\s+(\w+)\s*[;=]', text[start:end]):
        tname = m.group(1)
        if '<' in tname: tname = tname.split('<')[0]
        if tname in ('return', 'new', 'if', 'for', 'while'): continue
        fields[m.group(2)] = _resolve(tname, imports, pkg)
    return fields

def _parse_method_params_types(text, start, end, imports, pkg):
    params = {}
    ptext = _get_method_params(text, start)
    if not ptext: return params
    inner = ptext[1:-1]
    for m in re.finditer(r'(\w+(?:<[^>]+>)?)\s+(\w+)', inner):
        tname = m.group(1)
        if '<' in tname: tname = tname.split('<')[0]
        if tname in ('final', 'return', 'new'): continue
        params[m.group(2)] = _resolve(tname, imports, pkg)
    return params

def _find_calls(text, start, end, field_types, imports, pkg):
    calls = []
    for m in re.finditer(r'(\w+)\.(\w+)\s*\(', text[start:end]):
        obj, method = m.group(1), m.group(2)
        if obj in field_types:
            calls.append((field_types[obj], method))
        elif obj in imports:
            calls.append((imports[obj], method))
    return calls

def _find_self_calls(text, start, end, fqn):
    calls = []
    for m in re.finditer(r'(?<!\w)(\w+)\s*\(', text[start:end]):
        name = m.group(1)
        if name in ('if', 'for', 'while', 'switch', 'catch', 'return', 'new', 'throw'): continue
        if text[start:start+m.start()].rstrip().endswith('.'):
            continue
        calls.append((fqn, name))
    return calls

def _find_bean_refs(text, start, end):
    refs = []
    for m in re.finditer(r'@(?:Qualifier|Resource)\s*\(\s*(?:name\s*=\s*)?"([^"]+)"', text[start:end]):
        refs.append(m.group(1))
    return refs

def _find_sql_annotations(text, start, end):
    refs = []
    for m in re.finditer(r'@(?:Select|Insert|Update|Delete)\s*\(\s*"([^"]+)"', text[start:end], re.IGNORECASE):
        sql = m.group(1)
        for t in re.findall(r'(?:FROM|INTO|UPDATE|JOIN)\s+(\w+)', sql, re.IGNORECASE):
            refs.append(t.lower())
    return refs

def _find_class_annotations(text, start, end):
    bean_name = None
    for m in re.finditer(r'@(?:Service|Component)\s*(?:\(\s*"([^"]+)"\s*\))?', text[start:end]):
        bean_name = m.group(1) if m.group(1) else None
    return bean_name

def _find_implements(text, start, end):
    impls = []
    m = re.search(r'implements\s+([\w\s,<>]+?)(?:\{|$)', text[start:end])
    if m:
        for t in m.group(1).split(','):
            t = t.strip()
            if t and '<' not in t:
                impls.append(t)
    return impls

def _find_class_header_end(text, start):
    for i in range(start, len(text)):
        if text[i] == '{': return i
    return -1

def _find_method_start(text, pos):
    i = pos
    while i < len(text) and text[i] in ' \t\n': i += 1
    j = i
    while True:
        k = j - 1
        while k >= 0 and text[k] in ' \t': k -= 1
        if k >= 0 and text[k] == '\n':
            prev_nl = text.rfind('\n', 0, k)
            line_start = prev_nl + 1 if prev_nl >= 0 else 0
            line_end = k
            while line_start < line_end and text[line_start] in ' \t': line_start += 1
            if line_start < line_end and text[line_start] == '@':
                j = line_start
                continue
        break
    return j

def _is_interface_method(text, start, end):
    seg = text[start:end]
    return ';' in seg and '{' not in seg.split(';')[0]

def scan(path: str, text: str) -> list[dict]:
    clean = _strip(text)
    starts = _lines(text)
    nodes = []
    imports = {}
    pkg = ''
    
    pm = re.search(r'package\s+([\w.]+)\s*;', clean)
    if pm: pkg = pm.group(1)
    
    for m in re.finditer(r'import\s+([\w.]+(?:\.\*)?)\s*;', clean):
        fqn = m.group(1)
        if fqn.endswith('.*'): continue
        parts = fqn.rsplit('.', 1)
        if len(parts) == 2: imports[parts[1]] = fqn
    
    for m in re.finditer(r'(?:public\s+)?(?:abstract\s+)?(?:interface|class)\s+(\w+)', clean):
        cname = m.group(1)
        cstart = _find_method_start(text, m.start())
        brace = _find_class_header_end(clean, cstart)
        if brace < 0: continue
        header_end = brace
        fqn = pkg + '.' + cname if pkg else cname
        
        annos = _find_annotations(text, cstart, header_end)
        bean_name = _find_class_annotations(text, cstart, header_end)
        impls = _find_implements(text, cstart, header_end)
        
        defs = ['type:' + fqn]
        if bean_name:
            defs.append('bean:' + bean_name)
        elif re.search(r'@(?:Service|Component|Repository|Controller|RestController|Configuration)\b', text[cstart:header_end]):
            defs.append('bean:' + _lower(cname))
        
        refs = []
        for impl in impls:
            resolved = _resolve(impl, imports, pkg)
            refs.append('type:' + resolved)
        
        nodes.append({
            'symbol': cname,
            'start': _ln(starts, cstart),
            'end': _ln(starts, header_end),
            'defs': sorted(set(defs)),
            'refs': sorted(set(refs)),
            'uncertain': False
        })
        
        body_start = brace + 1
        body_end = _find_matching(clean, brace)
        if body_end < 0: body_end = len(clean)
        
        field_types = _parse_field_types(clean, body_start, body_end, imports, pkg)
        bean_fields = {}
        for bm in re.finditer(r'@(?:Qualifier\s*\(\s*(?:name\s*=\s*)?"([^"]+)"\s*\)|Resource\s*\(\s*name\s*=\s*"([^"]+)"\s*\))\s*(?:private|protected|public)?\s*(?:final\s+)?\w+(?:<[^>]+>)?\s+\w+\s*[;=]', text[body_start:body_end]):
            bn = bm.group(1) or bm.group(2)
            after_anno = bm.group(0).rsplit(')', 1)[-1]
            fm = re.match(r'\s*(?:private|protected|public)?\s*(?:final\s+)?\w+(?:<[^>]+>)?\s+(\w+)\s*[;=]', after_anno)
            if fm and bn:
                bean_fields[fm.group(1)] = bn
        
        is_interface = 'interface' in text[cstart:header_end]
        
        for mm in re.finditer(r'(?:public|protected|private)?\s*(?:static\s+)?(?:final\s+)?(\w+(?:<[^>]+>)?)\s+(\w+)\s*\(', clean[body_start:body_end]):
            ret_type = mm.group(1)
            if '<' in ret_type: ret_type = ret_type.split('<')[0]
            if ret_type in ('if', 'for', 'while', 'switch', 'catch', 'return', 'new', 'class', 'interface'): continue
            
            mname = mm.group(2)
            mstart = body_start + mm.start()
            mstart = _find_method_start(text, mstart)
            
            if is_interface:
                semi = _find_semicolon(clean, body_start + mm.end())
                if semi < 0: continue
                mend = semi
                mdefs = ['decl:' + fqn + '.' + mname]
                mrefs = ['call:' + fqn + '.' + mname]
                sql_refs = _find_sql_annotations(text, mstart, mend)
                for s in sql_refs:
                    mrefs.append('sql:' + s)
                    mdefs.append('call:' + fqn + '.' + mname)
            else:
                paren_open = clean.index('(', body_start + mm.start())
                paren_close = _find_matching(clean, paren_open, '(', ')')
                if paren_close < 0: continue
                brace_pos = clean.index('{', paren_close) if '{' in clean[paren_close:paren_close+50] else -1
                if brace_pos < 0: continue
                mend = _find_matching(clean, brace_pos)
                if mend < 0: continue
                
                mdefs = ['call:' + fqn + '.' + mname]
                for impl in impls:
                    resolved = _resolve(impl, imports, pkg)
                    mdefs.append('call:' + resolved + '.' + mname)
                
                mrefs = ['type:' + fqn]
                
                param_types = _parse_method_params_types(text, body_start + mm.start(), paren_close, imports, pkg)
                all_types = {**field_types, **param_types}
                
                calls = _find_calls(clean, brace_pos + 1, mend, all_types, imports, pkg)
                for ct, cm in calls:
                    mrefs.append('call:' + ct + '.' + cm)
                
                self_calls = _find_self_calls(clean, brace_pos + 1, mend, fqn)
                for sf, sm in self_calls:
                    if sm not in ('if', 'for', 'while', 'switch', 'catch', 'return', 'new', 'throw'):
                        mrefs.append('call:' + sf + '.' + sm)
                
                bean_refs = _find_bean_refs(text, body_start + mm.start(), body_start + mm.end())
                for b in bean_refs:
                    mrefs.append('bean:' + b)
                body_seg = clean[brace_pos + 1:mend]
                for fname, bn in bean_fields.items():
                    if re.search(r'\b' + re.escape(fname) + r'\.', body_seg):
                        mrefs.append('bean:' + bn)
                
                sql_refs = _find_sql_annotations(text, mstart, mend)
                for s in sql_refs:
                    mrefs.append('sql:' + s)
            
            uncertain = 'reflect' in text[mstart:mend].lower() or 'Class.forName' in text[mstart:mend]
            if not is_interface:
                body_seg = clean[brace_pos + 1:mend]
                for um in re.finditer(r'(\w+)\.(\w+)\s*\(', body_seg):
                    if um.group(1) not in all_types and um.group(1) not in imports and um.group(1) not in ('this', 'super'):
                        uncertain = True
                        break
                if re.search(r'\)\.\w+\s*\(', body_seg):
                    uncertain = True
            
            nodes.append({
                'symbol': mname,
                'start': _ln(starts, mstart),
                'end': _ln(starts, mend),
                'defs': sorted(set(mdefs)),
                'refs': sorted(set(mrefs)),
                'uncertain': uncertain
            })
    
    return nodes
