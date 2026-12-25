"""Context-aware shadow review with deterministic gates and context graph resolution."""

import fnmatch
import hashlib
import json

from . import analysis as a
from . import efficient
from . import context_graph


def assess(cfg, snap, checks, api_key=None):
    """Run context-enhanced review assessment.

    Applies deterministic local checks first, then context graph resolution,
    then delegates to efficient.assess or efficient.fallback.
    """
    return _review(cfg, snap, checks, api_key=api_key, fallback_reason=None)


def fallback(cfg, snap, checks, reason):
    """Run context-enhanced review via fallback path.

    Applies the same gates and context resolution as assess,
    but delegates to efficient.fallback instead of efficient.assess.
    """
    return _review(cfg, snap, checks, api_key=None, fallback_reason=reason)


def _review(cfg, snap, checks, api_key=None, fallback_reason=None):
    """Shared review logic for both assess and fallback entry points."""
    # --- Phase 1: Deterministic local checks (no model) ---
    lf = a._run_local_checks(snap)
    if a._has_blocking_local(lf):
        return a._build_result(
            'HOLD', 'HIGH', lf, ['deterministic blocking local rule']
        )

    # --- Phase 2: Validate changed_lines / removed_lines ---
    changed_lines = snap.get('changed_lines', 0)
    removed_lines = snap.get('removed_lines', 0)
    max_lines = cfg.get('max_lines', 5000)

    if (
        not isinstance(changed_lines, int) or isinstance(changed_lines, bool)
        or not isinstance(removed_lines, int) or isinstance(removed_lines, bool)
        or not (0 <= removed_lines < changed_lines <= max_lines)
    ):
        return a._build_result(
            'ESCALATE', 'HIGH', lf,
            ['invalid changed_lines or removed_lines']
        )

    # --- Phase 3: Build temporary cfg and snap (never mutate originals) ---
    tmp_cfg = dict(cfg)
    tmp_cfg['_with_context'] = True
    tmp_cfg['risk_patterns'] = []

    tmp_snap = dict(snap)
    if removed_lines > 0:
        tmp_snap['changed_lines'] = changed_lines - removed_lines

    # --- Phase 4: Validate snap with temporary config ---
    validation_reasons = a._check_snap_valid(tmp_cfg, tmp_snap)
    if validation_reasons:
        return a._build_result(
            'ESCALATE', 'HIGH', lf,
            list(validation_reasons)
        )

    # --- Phase 5: Compute gate reasons ---
    gates = []
    if removed_lines > 0:
        gates.append('removed_lines')

    orig_risk_patterns = cfg.get('risk_patterns', [])
    for file_path in tmp_snap.get('lines', []):
        if any(fnmatch.fnmatch(file_path, pat) for pat in orig_risk_patterns):
            gates.append('risk_pattern')
            break

    if any(f.endswith('.xml') for f in tmp_snap.get('lines', [])):
        gates.append('xml_change')

    # --- Phase 6: Group files and resolve context graph ---
    groups = efficient._group(tmp_snap, tmp_cfg)

    try:
        resolved, uncertainties = context_graph.resolve(tmp_cfg, tmp_snap, groups)
    except Exception:
        return a._build_result(
            'ESCALATE', 'HIGH', lf, ['context unavailable']
        )

    if len(resolved) != len(groups):
        return a._build_result(
            'ESCALATE', 'HIGH', lf, ['context unavailable']
        )

    gates.extend(uncertainties)

    # --- Phase 7: Attach context data to temporary config ---
    tmp_cfg['_context_groups'] = resolved
    tmp_cfg['_context_key'] = _compute_context_key(
        dict(cfg, revision_sha=snap.get('revision_sha')), groups, resolved, gates, removed_lines
    )

    # --- Phase 8: Delegate to efficient module ---
    if fallback_reason is not None:
        result = efficient.fallback(tmp_cfg, tmp_snap, checks, fallback_reason)
    else:
        result = efficient.assess(tmp_cfg, tmp_snap, checks, api_key)

    # --- Phase 9: Apply gates to result ---
    if gates:
        result.setdefault('reasons', []).extend(gates)
        if result.get('verdict') == 'PASS':
            result['verdict'] = 'ESCALATE'
            result['risk'] = 'HIGH'

    # --- Phase 10: Attach context summary ---
    result['context_summary'] = _build_context_summary(
        groups, resolved, gates
    )

    return result


def _compute_context_key(cfg, groups, resolved, gates, removed_lines):
    """Compute a stable SHA-256 key for the context state."""
    context_config = {
        k: v for k, v in cfg.items() if k.startswith('context_')
    }
    payload = {
        'version': 'ctx1',
        'project': cfg.get('project', ''),
        'revision_sha': cfg.get('revision_sha', ''),
        'groups': groups,
        'resolved': resolved,
        'gates': gates,
        'removed_lines': removed_lines,
        'risk_patterns': cfg.get('risk_patterns', []),
        'context_config': context_config,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _build_context_summary(groups, resolved, gates):
    """Build a compact summary of context resolution state.

    Contains only structural metadata: group counts, node counts,
    byte sizes, gate codes, and per-group anchors.
    Never includes text, symbol, via, prompts, or source code.
    """
    total_nodes = sum(len(nodes) for nodes in resolved)
    total_bytes = sum(
        len(json.dumps(nodes, ensure_ascii=False, separators=(',', ':')).encode('utf-8')) for nodes in resolved
    )

    anchors = []
    for group_nodes in resolved:
        group_anchors = []
        for node in group_nodes:
            group_anchors.append({
                'path': node.get('path', ''),
                'start': node.get('start', 0),
                'end': node.get('end', 0),
                'depth': node.get('depth', 0),
                'direction': node.get('direction', ''),
            })
        anchors.append(group_anchors)

    return {
        'groups': len(groups),
        'nodes': total_nodes,
        'bytes': total_bytes,
        'gates': gates,
        'anchors': anchors,
    }
