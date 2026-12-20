"""Policy module for shadow review: decide and ci_valid."""

import re
from typing import Any

CONFLICT_MARKER_PREFIX = "<<<<<<< "

_SQL_DELETE_ALL_RE = re.compile(
    rb'^[ \t]*DELETE[ \t]+FROM[ \t]+[A-Za-z_][A-Za-z0-9_]*[ \t]*;[ \t]*$',
    re.IGNORECASE,
)

_TECH_REVIEW_EXTENSIONS = ('.java', '.sql')


def _scan_conflict_markers(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Scan snapshot lines for conflict markers at line start."""
    findings: list[dict[str, Any]] = []
    lines_map = snapshot.get('lines', {})
    if not isinstance(lines_map, dict):
        return findings
    for path, lines in lines_map.items():
        if not isinstance(path, str) or not isinstance(lines, dict):
            continue
        for line_str, content in lines.items():
            if not isinstance(content, str):
                continue
            if content.startswith(CONFLICT_MARKER_PREFIX):
                try:
                    line_no = int(line_str)
                except (ValueError, TypeError):
                    continue
                findings.append({
                    'rule_id': 'CONFLICT_MARKER',
                    'severity': 'P1',
                    'path': path,
                    'line': line_no,
                    'quote': content,
                    'explanation': (
                        'A merge conflict marker was detected at the '
                        'beginning of this line. This indicates an '
                        'unresolved merge conflict in the source.'
                    ),
                    'suggestion': (
                        'Resolve the merge conflict by choosing the '
                        'correct version of the code and removing all '
                        'conflict markers before committing.'
                    ),
                })
    return findings


def _scan_sql_delete_all(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Scan snapshot for SQL files containing bare DELETE FROM <table>; lines."""
    findings: list[dict[str, Any]] = []
    lines_map = snapshot.get('lines', {})
    if not isinstance(lines_map, dict):
        return findings
    for path, lines in lines_map.items():
        if not isinstance(path, str) or not path.endswith('.sql'):
            continue
        if not isinstance(lines, dict):
            continue
        for line_str, content in lines.items():
            if not isinstance(content, str):
                continue
            try:
                raw = content.encode('ascii')
            except UnicodeEncodeError:
                continue
            if _SQL_DELETE_ALL_RE.match(raw):
                try:
                    line_no = int(line_str)
                except (ValueError, TypeError):
                    continue
                findings.append({
                    'rule_id': 'SQL_DELETE_ALL',
                    'severity': 'P1',
                    'path': path,
                    'line': line_no,
                    'quote': content,
                    'explanation': (
                        'A bare DELETE FROM statement without a WHERE '
                        'clause was detected. The source matches an '
                        'unconditional delete form; please verify '
                        'whether this statement is actually executed.'
                    ),
                    'suggestion': (
                        'Confirm whether a WHERE clause is required to '
                        'limit the deletion scope, or whether this is an '
                        'intentional full-table operation.'
                    ),
                })
    return findings


def _validate_tech_review(
    finding: dict[str, Any],
    snapshot: dict[str, Any],
) -> tuple[bool, str | None]:
    """Validate a TECH_REVIEW finding against the snapshot."""
    if finding.get('rule_id') != 'TECH_REVIEW':
        return False, 'rule_id is not TECH_REVIEW'
    path = finding.get('path')
    if not isinstance(path, str) or not path:
        return False, 'path is missing or not a string'
    if not any(path.endswith(ext) for ext in _TECH_REVIEW_EXTENSIONS):
        return False, 'path does not end with .java or .sql'
    line = finding.get('line')
    if not isinstance(line, int) or isinstance(line, bool) or line <= 0:
        return False, 'line is not a positive integer'
    quote = finding.get('quote')
    if not isinstance(quote, str) or not quote:
        return False, 'quote is missing or not a string'
    explanation = finding.get('explanation')
    if not isinstance(explanation, str) or not explanation.strip():
        return False, 'explanation is missing or empty'
    suggestion = finding.get('suggestion')
    if not isinstance(suggestion, str) or not suggestion.strip():
        return False, 'suggestion is missing or empty'
    severity = finding.get('severity')
    if not isinstance(severity, str) or severity not in ('P0', 'P1', 'P2', 'P3'):
        return False, 'severity is missing or not one of P0-P3'
    lines_map = snapshot.get('lines', {})
    if not isinstance(lines_map, dict):
        return False, 'snapshot lines not available'
    file_lines = lines_map.get(path)
    if not isinstance(file_lines, dict):
        return False, 'path not found in snapshot'
    actual = file_lines.get(str(line))
    if actual is None:
        return False, 'line number not found in snapshot'
    if actual != quote:
        return False, 'quote does not match snapshot content'
    return True, None


def ci_valid(snapshot: dict[str, Any], ci: Any) -> bool:
    """Check whether CI evidence is valid for the given snapshot."""
    if not isinstance(ci, dict) or not isinstance(snapshot, dict):
        return False
    if ci.get('status') != 'SUCCESS':
        return False
    if ci.get('required_passed') is not True:
        return False
    snap_rev = snapshot.get('revision_sha')
    snap_base = snapshot.get('base_sha')
    if not isinstance(snap_rev, str) or not snap_rev:
        return False
    if not isinstance(snap_base, str) or not snap_base:
        return False
    if ci.get('revision_sha') != snap_rev:
        return False
    if ci.get('base_sha') != snap_base:
        return False
    return True


def decide(
    snapshot: dict[str, Any],
    report: dict[str, Any],
    ci: Any,
) -> dict[str, Any]:
    """Decide the verdict for a shadow review.

    Returns dict with keys: verdict, ci_ok, findings, reasons.
    """
    reasons: list[str] = []
    all_findings: list[dict[str, Any]] = []

    ci_ok = ci_valid(snapshot, ci)
    if not ci_ok:
        reasons.append('CI evidence is missing or invalid')

    local_conflict = _scan_conflict_markers(snapshot)
    local_sql = _scan_sql_delete_all(snapshot)
    for f in local_conflict + local_sql:
        all_findings.append(f)

    has_confirmed = len(local_conflict) > 0 or len(local_sql) > 0

    report_complete = (
        isinstance(report, dict)
        and report.get('complete') is True
        and isinstance(report.get('findings'), list)
    )
    if not report_complete:
        reasons.append('Report is incomplete or missing')

    model_findings_raw: list[Any] = []
    if isinstance(report, dict):
        raw = report.get('findings')
        if isinstance(raw, list):
            model_findings_raw = raw

    pending_tech: list[dict[str, Any]] = []
    invalid_reasons: list[str] = []

    for mf in model_findings_raw:
        if not isinstance(mf, dict):
            invalid_reasons.append('Non-dict finding in report')
            continue
        rule_id = mf.get('rule_id')
        if rule_id == 'TECH_REVIEW':
            ok, reason = _validate_tech_review(mf, snapshot)
            if ok:
                pending_tech.append(mf)
            else:
                invalid_reasons.append(f'TECH_REVIEW validation failed: {reason}')
        elif rule_id in ('CONFLICT_MARKER', 'SQL_DELETE_ALL'):
            path = mf.get('path')
            line = mf.get('line')
            quote = mf.get('quote')
            if (
                not isinstance(path, str)
                or not isinstance(line, int)
                or isinstance(line, bool)
                or not isinstance(quote, str)
            ):
                invalid_reasons.append(f'Finding for {rule_id} has invalid fields')
                continue
            lines_map = snapshot.get('lines', {})
            if not isinstance(lines_map, dict):
                invalid_reasons.append('Snapshot lines not available')
                continue
            file_lines = lines_map.get(path)
            if not isinstance(file_lines, dict):
                invalid_reasons.append(f'Path {path} not found in snapshot')
                continue
            actual = file_lines.get(str(line))
            if actual is None or actual != quote:
                invalid_reasons.append(
                    f'Finding for {rule_id} at {path}:{line} does not match snapshot'
                )
                continue
            already = any(
                ef['rule_id'] == rule_id and ef['path'] == path and ef['line'] == line
                for ef in all_findings
            )
            if not already:
                invalid_reasons.append(
                    f'Model-reported {rule_id} at {path}:{line} not confirmed by local scan'
                )
        else:
            invalid_reasons.append(f'Unknown rule_id: {rule_id}')

    for tr in pending_tech:
        all_findings.append({
            'rule_id': tr.get('rule_id'),
            'severity': tr.get('severity'),
            'path': tr.get('path'),
            'line': tr.get('line'),
            'quote': tr.get('quote'),
            'explanation': tr.get('explanation'),
            'suggestion': tr.get('suggestion'),
            'status': 'pending_review',
        })

    reasons.extend(invalid_reasons)

    if has_confirmed:
        verdict = 'HOLD'
        if pending_tech:
            reasons.append('Pending tech reviews alongside confirmed violations')
        if invalid_reasons:
            reasons.append('Some model findings could not be validated')
    elif not report_complete or pending_tech or invalid_reasons:
        verdict = 'ESCALATE'
        if not report_complete:
            reasons.append('Report is incomplete')
        if pending_tech:
            reasons.append('Pending tech reviews require human review')
        if invalid_reasons:
            reasons.append('Some model findings could not be validated')
    else:
        verdict = 'PASS'

    return {
        'verdict': verdict,
        'ci_ok': ci_ok,
        'findings': all_findings,
        'reasons': reasons,
    }
