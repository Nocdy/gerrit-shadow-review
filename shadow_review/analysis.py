"""Analysis module for shadow review: assess and fallback."""

import hashlib
import json
import fnmatch
from typing import Any

from . import model, policy

_VALID_REASONS = frozenset({
    'retry_exhausted', 'deadline', 'auth', 'invalid', 'budget',
    'incomplete', 'temporary', 'rate', 'checkpoint',
})

_AUTO_EXTS = ('.java', '.sql')
_MAX_OUTPUT = 512
_PROMPT_VER = '2'

_TECH_EXT = ('.java', '.sql')

_CORRECTNESS_KW = frozenset({
    'transaction', 'synchronized', 'thread', 'service', 'concurrent',
    '@Transactional', 'ExecutorService', 'lock',
})
_DATABASE_KW = frozenset({
    'select', 'insert', 'update', 'delete', 'mapper', 'sql', 'query',
    'jdbc', 'mybatis',
})
_SECURITY_KW = frozenset({
    'auth', 'permission', 'token', 'password', 'secret', 'credential',
    'login', 'security', 'access', 'privilege',
})


_FP_SCHEMA = 'fp2'


def _fingerprint(cfg: dict, snap: dict, checks: dict) -> str:
    """Compute a deterministic fingerprint binding identity, plan, and policy."""
    lines_map = snap.get('lines', {})
    file_roles: dict[str, list[str]] = {}
    if isinstance(lines_map, dict):
        for path in sorted(lines_map.keys()):
            lines = lines_map[path]
            if not isinstance(lines, dict) or not lines:
                continue
            text = '\n'.join(lines[k] for k in sorted(lines.keys(), key=lambda x: int(x) if x.isdigit() else 0))
            lower_path = path.lower()
            lower_text = text.lower()
            roles = ['main']
            if any(kw in lower_text for kw in _CORRECTNESS_KW):
                roles.append('correctness')
            if any(kw in lower_text for kw in _DATABASE_KW):
                roles.append('database')
            if any(kw in lower_text for kw in _SECURITY_KW):
                roles.append('security')
            if lower_path.endswith('.sql') or 'mapper' in lower_path:
                if 'database' not in roles:
                    roles.append('database')
            if any(kw in lower_path for kw in ('service', 'controller')) or 'concurrent' in lower_text or 'transaction' in lower_text:
                if 'correctness' not in roles:
                    roles.append('correctness')
            if 'auth' in lower_path or 'controller' in lower_path:
                if 'security' not in roles:
                    roles.append('security')
            file_roles[path] = sorted(roles)
    source_lines: dict[str, dict[str, str]] = {}
    if isinstance(lines_map, dict):
        for path in sorted(lines_map.keys()):
            lines = lines_map[path]
            if isinstance(lines, dict):
                source_lines[path] = {k: lines[k] for k in sorted(lines.keys())}
    effective_policy_version = cfg.get('policy_version', 1)
    risk_patterns = sorted(cfg.get('risk_patterns', []))
    thresholds = {
        'max_calls': cfg.get('max_calls', 10),
        'max_tokens': cfg.get('max_tokens', 100000),
        'max_retries': cfg.get('max_retries', 3),
        'max_files': cfg.get('max_files', 50),
        'max_lines': cfg.get('max_lines', 5000),
        'model_stream': cfg.get('model_stream', False),
        'model_output_tokens': cfg.get('model_output_tokens', 512),
        'model_timeout_seconds': cfg.get('model_timeout_seconds', 120),
        'review_profile': cfg.get('review_profile', ''),
    }
    payload = {
        'schema': _FP_SCHEMA,
        'instance': str(snap.get('instance', '')),
        'project': str(snap.get('project', '')),
        'change': str(snap.get('change', '')),
        'revision_sha': str(snap.get('revision_sha', '')),
        'base_sha': str(snap.get('base_sha', '')),
        'patch_set': str(snap.get('patch_set', '')),
        'model_name': str(cfg.get('model_name', '')),
        'model_url': str(cfg.get('model_url', '')),
        'prompt_ver': _PROMPT_VER,
        'policy_version': effective_policy_version,
        'risk_patterns': risk_patterns,
        'thresholds': thresholds,
        'source_lines': source_lines,
        'file_roles': file_roles,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _plan_units(cfg: dict, snap: dict) -> list[dict[str, Any]]:
    """Build the review plan: one main unit per file plus role overlays."""
    lines_map = snap.get('lines', {})
    if not isinstance(lines_map, dict):
        return []
    units: list[dict[str, Any]] = []
    for path in sorted(lines_map.keys()):
        lines = lines_map[path]
        if not isinstance(lines, dict) or not lines:
            continue
        text = '\n'.join(lines[k] for k in sorted(lines.keys(), key=lambda x: int(x) if x.isdigit() else 0))
        lower_path = path.lower()
        lower_text = text.lower()
        roles = ['main']
        if any(kw in lower_text for kw in _CORRECTNESS_KW):
            roles.append('correctness')
        if any(kw in lower_text for kw in _DATABASE_KW):
            roles.append('database')
        if any(kw in lower_text for kw in _SECURITY_KW):
            roles.append('security')
        if lower_path.endswith('.sql') or 'mapper' in lower_path:
            if 'database' not in roles:
                roles.append('database')
        if any(kw in lower_path for kw in ('service', 'controller')) or 'concurrent' in lower_text or 'transaction' in lower_text:
            if 'correctness' not in roles:
                roles.append('correctness')
        if 'auth' in lower_path or 'controller' in lower_path:
            if 'security' not in roles:
                roles.append('security')
        units.append({'path': path, 'roles': roles, 'text': text})
    return units


def _unit_key(path: str, role: str) -> str:
    return f'{path}::{role}'


def _check_deadline(checks: dict) -> bool:
    """Return True if deadline has NOT been exceeded."""
    import time
    dl = checks.get('deadline')
    if dl is None:
        return True
    return time.time() < float(dl)


def _reserve(cfg: dict, checks: dict, scoped_snap: dict, path: str, role: str) -> bool:
    """Check and deduct budget for one unit call. Returns True if allowed."""
    calls_used = checks.get('calls', 0)
    tokens_used = checks.get('tokens', 0)
    max_calls = cfg.get('max_calls', 10)
    max_tokens = cfg.get('max_tokens', 100000)
    if calls_used >= max_calls:
        return False
    if tokens_used >= max_tokens:
        return False
    if not _check_deadline(checks):
        return False
    ukey = _unit_key(path, role)
    unit_attempts = checks.get('attempts', {}).get(ukey, 0)
    max_retries = cfg.get('max_retries', 3)
    if unit_attempts >= 1 + min(3, max_retries):
        return False
    # Conservative input estimate using real role and scoped snapshot
    sys_prompt = model._build_system_prompt(role)
    user_content = model._build_user_content(scoped_snap)
    input_bytes = len(sys_prompt.encode('utf-8')) + len(user_content.encode('utf-8')) + 256
    total_needed = tokens_used + input_bytes + cfg.get('model_output_tokens', 512)
    if total_needed > max_tokens:
        return False
    # Atomic deduction of all three counters
    checks['calls'] = calls_used + 1
    checks['tokens'] = total_needed
    attempts = checks.setdefault('attempts', {})
    attempts[ukey] = attempts.get(ukey, 0) + 1
    return True


def _save_checks(cfg: dict, checks: dict) -> None:
    """Persist checks via callback if available."""
    cb = cfg.get('_save_checks')
    if callable(cb):
        cb(checks)


_ALLOWED_RULE_IDS = frozenset({'TECH_REVIEW', 'CONFLICT_MARKER', 'SQL_DELETE_ALL'})


def _validate_finding(f: dict, scoped_snap: dict) -> bool:
    """Validate a finding has required fields and quote matches scoped snapshot."""
    if not isinstance(f, dict):
        return False
    path = f.get('path')
    line = f.get('line')
    quote = f.get('quote')
    rule_id = f.get('rule_id')
    severity = f.get('severity')
    if not isinstance(path, str) or not path:
        return False
    if not isinstance(line, int) or isinstance(line, bool) or line <= 0:
        return False
    if not isinstance(quote, str) or not quote:
        return False
    if not isinstance(rule_id, str) or not rule_id:
        return False
    if rule_id not in _ALLOWED_RULE_IDS:
        return False
    if not isinstance(severity, str) or severity not in ('P0', 'P1', 'P2', 'P3'):
        return False
    if rule_id == 'TECH_REVIEW':
        ok, _reason = policy._validate_tech_review(f, scoped_snap)
        if not ok:
            return False
    if rule_id in ('CONFLICT_MARKER', 'SQL_DELETE_ALL'):
        local_checks = _run_local_checks(scoped_snap)
        found = any(
            lf.get('rule_id') == rule_id
            and lf.get('path') == path
            and lf.get('line') == line
            and lf.get('quote') == quote
            and lf.get('severity') == severity
            for lf in local_checks
        )
        if not found:
            return False
    lines_map = scoped_snap.get('lines', {})
    if not isinstance(lines_map, dict):
        return False
    file_lines = lines_map.get(path)
    if not isinstance(file_lines, dict):
        return False
    actual = file_lines.get(str(line))
    if actual is None or actual != quote:
        return False
    return True


def _trusted_explanation(rule_id: str, severity: str) -> str:
    """Return a trusted template explanation, never model text."""
    templates = {
        'CONFLICT_MARKER': 'Merge conflict marker detected in source.',
        'SQL_DELETE_ALL': 'Unconditional DELETE FROM without WHERE clause.',
        'TECH_REVIEW': 'Technical review finding requiring human verification.',
    }
    return templates.get(rule_id, 'Finding requires human review.')


def _trusted_suggestion(rule_id: str) -> str:
    """Return a trusted template suggestion."""
    templates = {
        'CONFLICT_MARKER': 'Resolve the merge conflict before committing.',
        'SQL_DELETE_ALL': 'Add a WHERE clause or confirm intentional full-table delete.',
        'TECH_REVIEW': 'Human reviewer should verify this finding.',
    }
    return templates.get(rule_id, 'Human review required.')


def _run_local_checks(snap: dict) -> list[dict[str, Any]]:
    """Run all trusted local policy checks on the snapshot."""
    findings: list[dict[str, Any]] = []
    findings.extend(policy._scan_conflict_markers(snap))
    findings.extend(policy._scan_sql_delete_all(snap))
    return findings


def _quote_hash(line_text: str) -> str:
    """SHA256 of the exact line UTF-8 bytes."""
    return hashlib.sha256(line_text.encode('utf-8')).hexdigest()


def _store_unit_result(
    units_done: dict,
    unit_findings: dict,
    ukey: str,
    findings: list[dict[str, Any]],
) -> None:
    """Store structured unit result: findings list with quote_hash per finding."""
    records: list[dict[str, Any]] = []
    for f in findings:
        records.append({
            'rule_id': f.get('rule_id'),
            'path': f.get('path'),
            'line': f.get('line'),
            'severity': f.get('severity'),
            'quote_hash': _quote_hash(f.get('quote', '')),
        })
    units_done[ukey] = True
    unit_findings[ukey] = records


def _restore_unit_findings(
    ukey: str,
    records: list[dict[str, Any]],
    snap: dict,
    planned_units: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Restore findings from structured records. Returns (findings, ok)."""
    parts = ukey.split('::')
    if len(parts) != 2:
        return [], False
    path, role = parts
    valid_roles = {'main', 'correctness', 'database', 'security', 'independent'}
    if role not in valid_roles:
        return [], False
    if planned_units is not None:
        found = False
        for u in planned_units:
            if u['path'] == path and role in u['roles']:
                found = True
                break
        if not found and role != 'independent':
            return [], False
    lines_map = snap.get('lines', {})
    if not isinstance(lines_map, dict) or path not in lines_map:
        return [], False
    file_lines = lines_map[path]
    if not isinstance(file_lines, dict):
        return [], False
    restored: list[dict[str, Any]] = []
    for rec in records:
        if not isinstance(rec, dict):
            return [], False
        r_rule = rec.get('rule_id')
        r_path = rec.get('path')
        r_line = rec.get('line')
        r_sev = rec.get('severity')
        r_qh = rec.get('quote_hash')
        if not isinstance(r_rule, str) or r_rule not in _ALLOWED_RULE_IDS:
            return [], False
        if not isinstance(r_path, str) or r_path != path:
            return [], False
        if not isinstance(r_line, int) or isinstance(r_line, bool) or r_line <= 0:
            return [], False
        if not isinstance(r_sev, str) or r_sev not in ('P0', 'P1', 'P2', 'P3'):
            return [], False
        if not isinstance(r_qh, str) or not r_qh:
            return [], False
        actual_line = file_lines.get(str(r_line))
        if actual_line is None:
            return [], False
        if _quote_hash(actual_line) != r_qh:
            return [], False
        finding = {
            'rule_id': r_rule,
            'severity': r_sev,
            'path': r_path,
            'line': r_line,
            'quote': actual_line,
            'explanation': _trusted_explanation(r_rule, r_sev),
            'suggestion': _trusted_suggestion(r_rule),
        }
        restored.append(finding)
    return restored, True


def _has_blocking_local(local_findings: list[dict[str, Any]]) -> bool:
    """Check if any local finding is P0 or P1 (blocking)."""
    return any(f.get('severity') in ('P0', 'P1') for f in local_findings)


def _build_result(
    verdict: str,
    risk: str,
    findings: list[dict[str, Any]],
    reasons: list[str],
) -> dict[str, Any]:
    """Build the result dict with contract fields."""
    return {
        'verdict': verdict,
        'risk': risk,
        'findings': findings,
        'reasons': reasons,
    }


def _deduplicate_findings(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate findings by (rule_id, path, line), keeping highest severity."""
    _sev_rank = {'P0': 0, 'P1': 1, 'P2': 2, 'P3': 3}
    best: dict[tuple, dict[str, Any]] = {}
    order: list[tuple] = []
    for f in findings:
        key = (f.get('rule_id'), f.get('path'), f.get('line'))
        if key not in best:
            order.append(key)
            best[key] = f
        else:
            cur = _sev_rank.get(best[key].get('severity', 'P3'), 3)
            new = _sev_rank.get(f.get('severity', 'P3'), 3)
            if new < cur:
                best[key] = f
    return [best[k] for k in order]


def _check_snap_valid(cfg: dict, snap: dict) -> list[str]:
    """Validate snapshot constraints. Returns list of failure reasons."""
    reasons: list[str] = []
    if snap.get('complete') is not True:
        reasons.append('Snapshot is not marked complete')
    lines_map = snap.get('lines', {})
    if not isinstance(lines_map, dict) or not lines_map:
        reasons.append('Snapshot has no file lines')
        return reasons
    changed_lines = snap.get('changed_lines', 0)
    if not isinstance(changed_lines, int) or isinstance(changed_lines, bool) or changed_lines <= 0:
        reasons.append(f'Invalid changed_lines: {changed_lines}')
        return reasons
    total_lines = 0
    for path, lines in lines_map.items():
        if not isinstance(path, str) or not isinstance(lines, dict):
            reasons.append(f'Invalid file entry: {path}')
            continue
        if not lines:
            reasons.append(f'Empty file lines for {path}')
            continue
        for ln, content in lines.items():
            if not isinstance(ln, str) or not ln.isdigit() or ln != str(int(ln)):
                reasons.append(f'Invalid line number {ln!r} in {path}')
                continue
            if not isinstance(content, str):
                reasons.append(f'Non-string content at {path}:{ln}')
                continue
            total_lines += 1
    if total_lines != changed_lines:
        reasons.append(f'Line count mismatch: {total_lines} vs changed_lines {changed_lines}')
    max_files = cfg.get('max_files', 50)
    max_lines = cfg.get('max_lines', 5000)
    if len(lines_map) > max_files:
        reasons.append(f'File count {len(lines_map)} exceeds max_files {max_files}')
    if total_lines > max_lines:
        reasons.append(f'Line count {total_lines} exceeds max_lines {max_lines}')
    # Check for unsupported file types
    for path in lines_map:
        if not isinstance(path, str):
            continue
        allowed_exts = _AUTO_EXTS + ('.xml',) if cfg.get('_with_context') is True else _AUTO_EXTS
        if not any(path.endswith(ext) for ext in allowed_exts):
            reasons.append(f'Unsupported file type: {path}')
    # Check risk patterns
    risk_patterns = cfg.get('risk_patterns', [])
    if isinstance(risk_patterns, list):
        for pattern in risk_patterns:
            if not isinstance(pattern, str):
                continue
            for path in lines_map:
                if isinstance(path, str) and fnmatch.fnmatch(path, pattern):
                    reasons.append(f'File {path} matches risk pattern {pattern}')
    return reasons


def _check_independent_needed(
    units: list[dict[str, Any]],
    checks: dict,
    snap: dict,
) -> list[dict[str, Any]]:
    """Determine which files need independent review based on findings."""
    # This is called after main reviews; files with issues get independent
    return []


def assess(
    cfg: dict[str, Any],
    snap: dict[str, Any],
    checks: dict[str, Any],
    api_key: str | None = None,
) -> dict[str, Any]:
    """Assess a snapshot for review. Returns result dict."""
    if cfg.get('review_profile') == 'slow':
        if cfg.get('context_dir'):
            from . import context_review
            return context_review.assess(cfg, snap, checks, api_key)
        from . import efficient
        return efficient.assess(cfg, snap, checks, api_key)

    reasons: list[str] = []
    all_findings: list[dict[str, Any]] = []

    # Validate snapshot
    snap_reasons = _check_snap_valid(cfg, snap)
    if snap_reasons:
        reasons.extend(snap_reasons)
        # Run local checks even on invalid snapshots
        local_findings = _run_local_checks(snap)
        all_findings.extend(local_findings)
        if _has_blocking_local(local_findings):
            return _build_result('HOLD', 'HIGH', all_findings, reasons)
        return _build_result('ESCALATE', 'HIGH', all_findings, reasons)

    # Run local checks first
    local_findings = _run_local_checks(snap)
    all_findings.extend(local_findings)

    # Check fingerprint
    fp = _fingerprint(cfg, snap, checks)
    stored_fp = checks.get('fingerprint')
    if stored_fp is not None and stored_fp != fp:
        reasons.append('Fingerprint mismatch - stale checks')
        if _has_blocking_local(local_findings):
            return _build_result('HOLD', 'HIGH', all_findings, reasons)
        return _build_result('ESCALATE', 'HIGH', all_findings, reasons)

    # If completion records exist but no fingerprint, fallback
    existing_units_done = checks.get('units_done', {})
    if existing_units_done and stored_fp is None:
        return fallback(cfg, snap, checks, 'checkpoint')

    checks['fingerprint'] = fp
    checks.setdefault('policy_version', 1)
    checks.setdefault('calls', 0)
    checks.setdefault('tokens', 0)
    checks.setdefault('attempts', {})
    checks.setdefault('units_done', {})
    checks.setdefault('unit_findings', {})

    # Build plan
    units = _plan_units(cfg, snap)
    if not units:
        reasons.append('No reviewable units in plan')
        if _has_blocking_local(local_findings):
            return _build_result('HOLD', 'HIGH', all_findings, reasons)
        return _build_result('ESCALATE', 'HIGH', all_findings, reasons)

    # Restore findings from checkpoint if available
    units_done = checks.get('units_done', {})
    unit_findings = checks.get('unit_findings', {})
    records = unit_findings
    if not isinstance(units_done, dict) or not isinstance(records, dict):
        return fallback(cfg, snap, checks, 'checkpoint')
    if set(units_done.keys()) != set(records.keys()):
        return fallback(cfg, snap, checks, 'checkpoint')
    if not all(v is True for v in units_done.values()):
        return fallback(cfg, snap, checks, 'checkpoint')
    if units_done and isinstance(records, dict):
        # Validate records structure
        if not isinstance(records, dict):
            return fallback(cfg, snap, checks, 'checkpoint')
        # Check key sets match
        if set(units_done.keys()) != set(records.keys()):
            return fallback(cfg, snap, checks, 'checkpoint')
        # Validate each unit's findings
        for ukey in units_done:
            rec_list = records.get(ukey, [])
            if not isinstance(rec_list, list):
                return fallback(cfg, snap, checks, 'checkpoint')
            restored, ok = _restore_unit_findings(ukey, rec_list, snap, units)
            if not ok:
                return fallback(cfg, snap, checks, 'checkpoint')
            all_findings.extend(restored)

    # Check if all units already done
    all_done = all(
        _unit_key(u['path'], r) in units_done
        for u in units
        for r in u['roles']
    )

    if not all_done:
        # Process each unit
        for unit in units:
            for role in unit['roles']:
                ukey = _unit_key(unit['path'], role)
                if ukey in units_done:
                    continue

                # Check deadline
                if not _check_deadline(checks):
                    reasons.append('Deadline exceeded')
                    break

                # Build scoped snapshot for this unit
                scoped_snap = {
                    'instance': snap.get('instance'),
                    'project': snap.get('project'),
                    'change': snap.get('change'),
                    'patch_set': snap.get('patch_set'),
                    'revision_sha': snap.get('revision_sha'),
                    'base_sha': snap.get('base_sha'),
                    'branch': snap.get('branch'),
                    'lines': {unit['path']: snap['lines'][unit['path']]},
                }

                # Reserve budget
                if not _reserve(cfg, checks, scoped_snap, unit['path'], role):
                    reasons.append('Budget exhausted or retry limit reached')
                    break

                # Save checks before calling model
                try:
                    _save_checks(cfg, checks)
                except Exception:
                    raise

                # Call model
                try:
                    report = model.review(
                        snapshot=scoped_snap,
                        replay=None,
                        model_url=cfg['model_url'],
                        model_name=cfg['model_name'],
                        api_key=api_key,
                        review_role=role,
                        max_output_tokens=cfg.get('model_output_tokens', 512),
                        stream=cfg.get('model_stream', False),
                        timeout_seconds=cfg.get('model_timeout_seconds', 120),
                        deadline=checks.get('deadline'),
                    )
                except model.GatewayError as e:
                    if e.kind in ('rate', 'temporary'):
                        raise
                    if e.kind in ('auth', 'invalid'):
                        return fallback(cfg, snap, checks, e.kind)
                    raise
                except Exception:
                    reasons.append(f'Model call failed for {ukey}')
                    break

                # Check deadline after model call
                if not _check_deadline(checks):
                    return fallback(cfg, snap, checks, 'deadline')

                # Validate report
                if not isinstance(report, dict) or report.get('complete') is not True:
                    reasons.append(f'Report incomplete for {ukey}')
                    break

                # Process findings
                if 'findings' not in report:
                    reasons.append(f'Missing findings in report for {ukey}')
                    break
                raw_findings = report['findings']
                if not isinstance(raw_findings, list):
                    reasons.append(f'Invalid findings format for {ukey}')
                    break

                unit_findings: list[dict[str, Any]] = []
                unit_valid = True
                for mf in raw_findings:
                    if not _validate_finding(mf, scoped_snap):
                        unit_valid = False
                        reasons.append(f'Invalid finding in {ukey}')
                        break
                    # Use trusted templates, not model text
                    finding = {
                        'rule_id': mf.get('rule_id'),
                        'severity': mf.get('severity'),
                        'path': mf.get('path'),
                        'line': mf.get('line'),
                        'quote': mf.get('quote'),
                        'explanation': _trusted_explanation(mf.get('rule_id', ''), mf.get('severity', '')),
                        'suggestion': _trusted_suggestion(mf.get('rule_id', '')),
                    }
                    unit_findings.append(finding)

                if not unit_valid:
                    break

                # Store unit result
                _store_unit_result(units_done, checks['unit_findings'], ukey, unit_findings)

                all_findings.extend(unit_findings)

                # Save checks after successful unit
                try:
                    _save_checks(cfg, checks)
                except Exception:
                    reasons.append('Failed to persist checks after unit')
                    break

            if reasons:
                break

    # Check deadline again before final decision
    if not _check_deadline(checks):
        reasons.append('Deadline exceeded before final decision')

    # Check for independent review needs
    # Files with P0/P1 findings or TECH_REVIEW need independent review
    needs_independent = set(u['path'] for u in units)

    # Run independent reviews for flagged files
    for path in sorted(needs_independent):
        indep_key = _unit_key(path, 'independent')
        if indep_key in units_done:
            # Rebuild main and independent key sets from records to detect severity disagreement on restart
            main_keys_restart = set()
            unit = next(u for u in units if u['path'] == path)
            for role in unit['roles']:
                mk = _unit_key(path, role)
                if mk in records:
                    for rec in records[mk]:
                        main_keys_restart.add((rec.get('rule_id'), rec.get('line'), rec.get('severity')))
            indep_keys_restart = set()
            if indep_key in records:
                for rec in records[indep_key]:
                    indep_keys_restart.add((rec.get('rule_id'), rec.get('line'), rec.get('severity')))
            if main_keys_restart != indep_keys_restart:
                reasons.append(f'Independent review disagrees with main for {path}')
            continue

        if not _check_deadline(checks):
            reasons.append('Deadline exceeded during independent review')
            break

        # Find the unit for this path
        unit = None
        for u in units:
            if u['path'] == path:
                unit = u
                break
        if unit is None:
            continue

        scoped_snap = {
            'instance': snap.get('instance'),
            'project': snap.get('project'),
            'change': snap.get('change'),
            'patch_set': snap.get('patch_set'),
            'revision_sha': snap.get('revision_sha'),
            'base_sha': snap.get('base_sha'),
            'branch': snap.get('branch'),
            'lines': {path: snap['lines'][path]},
        }

        if not _reserve(cfg, checks, scoped_snap, path, 'independent'):
            reasons.append('Budget exhausted for independent review')
            break

        try:
            _save_checks(cfg, checks)
        except Exception:
            raise

        try:
            report = model.review(
                snapshot=scoped_snap,
                replay=None,
                model_url=cfg['model_url'],
                model_name=cfg['model_name'],
                api_key=api_key,
                review_role='independent',
                max_output_tokens=cfg.get('model_output_tokens', 512),
                stream=cfg.get('model_stream', False),
                timeout_seconds=cfg.get('model_timeout_seconds', 120),
                deadline=checks.get('deadline'),
            )
        except model.GatewayError as e:
            if e.kind in ('rate', 'temporary'):
                raise
            if e.kind in ('auth', 'invalid'):
                return fallback(cfg, snap, checks, e.kind)
            raise
        except Exception:
            reasons.append(f'Independent review failed for {path}')
            break

        # Check deadline after model call
        if not _check_deadline(checks):
            return fallback(cfg, snap, checks, 'deadline')

        if not isinstance(report, dict) or report.get('complete') is not True:
            reasons.append(f'Independent review incomplete for {path}')
            break

        if 'findings' not in report:
            reasons.append(f'Missing findings in independent report for {path}')
            break
        raw_findings = report['findings']
        if not isinstance(raw_findings, list):
            reasons.append(f'Invalid independent findings for {path}')
            break

        indep_findings: list[dict[str, Any]] = []
        indep_valid = True
        for mf in raw_findings:
            if not _validate_finding(mf, scoped_snap):
                indep_valid = False
                reasons.append(f'Invalid independent finding for {path}')
                break
            finding = {
                'rule_id': mf.get('rule_id'),
                'severity': mf.get('severity'),
                'path': mf.get('path'),
                'line': mf.get('line'),
                'quote': mf.get('quote'),
                'explanation': _trusted_explanation(mf.get('rule_id', ''), mf.get('severity', '')),
                'suggestion': _trusted_suggestion(mf.get('rule_id', '')),
            }
            indep_findings.append(finding)

        if not indep_valid:
            break

        # Store independent unit result
        _store_unit_result(units_done, checks['unit_findings'], indep_key, indep_findings)

        # Check if independent agrees with main
        main_keys = set()
        for f in all_findings:
            if f.get('path') == path:
                main_keys.add((f.get('rule_id'), f.get('line'), f.get('severity')))
        indep_keys = set()
        for f in indep_findings:
            indep_keys.add((f.get('rule_id'), f.get('line'), f.get('severity')))

        if main_keys != indep_keys:
            reasons.append(f'Independent review disagrees with main for {path}')

        all_findings.extend(indep_findings)

        try:
            _save_checks(cfg, checks)
        except Exception:
            reasons.append('Failed to persist checks after independent review')
            break

    # Deduplicate
    all_findings = _deduplicate_findings(all_findings)

    # Determine verdict
    has_blocking = _has_blocking_local(local_findings)
    has_tech_review = any(f.get('rule_id') == 'TECH_REVIEW' for f in all_findings)
    has_independent_disagree = any('Independent review disagrees' in r for r in reasons)

    # Check if all units completed successfully
    all_units_complete = all(
        _unit_key(u['path'], r) in units_done
        for u in units
        for r in u['roles']
    ) and all(
        _unit_key(u['path'], 'independent') in units_done
        for u in units
    )

    if has_blocking:
        verdict = 'HOLD'
        risk = 'HIGH'
        if has_tech_review:
            reasons.append('Pending tech reviews alongside confirmed violations')
    elif not all_units_complete or has_tech_review or has_independent_disagree or all_findings or reasons:
        verdict = 'ESCALATE'
        risk = 'HIGH'
        if not all_units_complete:
            reasons.append('Not all review units completed')
        if has_tech_review:
            reasons.append('Pending tech reviews require human review')
        if has_independent_disagree:
            reasons.append('Independent review disagreement')
    else:
        verdict = 'PASS'
        risk = 'LOW'

    return _build_result(verdict, risk, all_findings, reasons)


def fallback(
    cfg: dict[str, Any],
    snap: dict[str, Any],
    checks: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    """Fallback when model is unavailable. Never returns PASS."""
    if cfg.get('review_profile') == 'slow':
        if cfg.get('context_dir'):
            from . import context_review
            return context_review.fallback(cfg, snap, checks, reason)
        from . import efficient
        return efficient.fallback(cfg, snap, checks, reason)

    if reason not in _VALID_REASONS:
        reason = 'incomplete'

    reasons: list[str] = [f'Fallback triggered: {reason}']
    all_findings: list[dict[str, Any]] = []

    # Run local checks
    local_findings = _run_local_checks(snap)
    all_findings.extend(local_findings)

    # Restore matching evidence from checks
    units_done = checks.get('units_done', {})
    unit_findings = checks.get('unit_findings', {})
    fp = _fingerprint(cfg, snap, checks)
    stored_fp = checks.get('fingerprint')

    if stored_fp == fp:
        # Fingerprint matches - validate and restore evidence
        records = unit_findings
        if isinstance(units_done, dict) and isinstance(records, dict) and set(units_done.keys()) == set(records.keys()):
            all_valid = True
            restored_findings: list[dict[str, Any]] = []
            for ukey in units_done:
                rec_list = records.get(ukey, [])
                if not isinstance(rec_list, list):
                    all_valid = False
                    break
                restored, ok = _restore_unit_findings(ukey, rec_list, snap, _plan_units(cfg, snap))
                if not ok:
                    all_valid = False
                    break
                restored_findings.extend(restored)
            if all_valid:
                all_findings.extend(restored_findings)

    # Check for blocking local findings
    has_blocking = _has_blocking_local(local_findings)

    if has_blocking:
        verdict = 'HOLD'
        risk = 'HIGH'
    else:
        verdict = 'ESCALATE'
        risk = 'HIGH'

    # Deduplicate
    all_findings = _deduplicate_findings(all_findings)

    return _build_result(verdict, risk, all_findings, reasons)
