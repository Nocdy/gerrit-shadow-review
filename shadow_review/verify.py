"""shadow_review/verify.py — verify(cfg, snap) -> {ok, pending, reason}."""
import hashlib
import json
import math
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import ipaddress

_SHA = re.compile(r'[0-9a-f]{40}')
_MAX_CI = 1048576
_TTL = 3600
_TIMEOUT = 30


def _reject(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError('duplicate keys')
        d[k] = v
    return d


def _no_nan(x):
    raise ValueError('NaN/Inf')


def _pos_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def _sha_ok(v):
    return isinstance(v, str) and bool(_SHA.fullmatch(v))


def _checks_ok(chk, req):
    if not isinstance(chk, dict):
        return False
    for name in req:
        c = chk.get(name)
        if not isinstance(c, dict):
            return False
        if c.get('status') != 'SUCCESS':
            return False
        if not _pos_int(c.get('run')):
            return False
        if not (isinstance(c.get('failed'), int) and not isinstance(c.get('failed'), bool) and c.get('failed') == 0):
            return False
        if not (isinstance(c.get('skipped'), int) and not isinstance(c.get('skipped'), bool) and c.get('skipped') == 0):
            return False
    return True


def _evidence_ok(ev, cfg, snap, profile, req):
    if not isinstance(ev, dict):
        return False, 'INVALID_EVIDENCE'
    if ev.get('project') != cfg['project']:
        return False, 'PROJECT_MISMATCH'
    if ev.get('revision_sha') != snap['revision_sha']:
        return False, 'REVISION_MISMATCH'
    if ev.get('base_sha') != snap['base_sha']:
        return False, 'BASE_MISMATCH'
    if ev.get('profile') != profile:
        return False, 'PROFILE_MISMATCH'
    st = ev.get('status')
    if st in ('PENDING', 'RUNNING'):
        return False, 'PENDING'
    if st != 'SUCCESS':
        return False, 'NOT_SUCCESS'
    if 'required_passed' in ev or 'SUCCESS' == st and 'checks' not in ev:
        return False, 'LEGACY_EVIDENCE'
    ca = ev.get('completed_at')
    if not isinstance(ca, (int, float)) or isinstance(ca, bool):
        return False, 'NO_COMPLETED_AT'
    if not math.isfinite(ca):
        return False, 'BAD_COMPLETED_AT'
    now = time.time()
    ttl = cfg.get('evidence_ttl_seconds', _TTL)
    if not isinstance(ttl, (int, float)) or isinstance(ttl, bool) or ttl <= 0 or not math.isfinite(ttl):
        return False, 'BAD_TTL'
    if ca > now or ca < now - ttl:
        return False, 'STALE_EVIDENCE'
    if not _checks_ok(ev.get('checks'), req):
        return False, 'CHECKS_FAILED'
    return True, 'VERIFIED'


def _read_ci(cfg, snap):
    chg, ps, rev, base = snap['change'], snap['patch_set'], snap['revision_sha'], snap['base_sha']
    fname = f'{chg}-{ps}-{rev}-{base}.json'
    ci_dir = cfg.get('ci_dir', '')
    if not ci_dir:
        return False, True, 'NO_CI_DIR'
    ci_dir = os.path.realpath(ci_dir)
    fpath = os.path.join(ci_dir, fname)
    if os.path.realpath(fpath) != fpath:
        return False, False, 'PATH_TRAVERSAL'
    if not os.path.exists(fpath):
        return False, True, 'FILE_MISSING'
    if os.path.islink(fpath) or not os.path.isfile(fpath):
        return False, False, 'BAD_FILE_TYPE'
    try:
        fd = os.open(fpath, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return False, False, 'OPEN_ERROR'
    try:
        st = os.fstat(fd)
        import stat as _stat
        if not _stat.S_ISREG(st.st_mode):
            return False, False, 'NOT_REGULAR_FILE'
        if st.st_size > _MAX_CI:
            return False, False, 'FILE_TOO_LARGE'
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > _MAX_CI:
                return False, False, 'FILE_TOO_LARGE'
            chunks.append(chunk)
        raw = b''.join(chunks)
    except OSError:
        return False, False, 'READ_ERROR'
    finally:
        os.close(fd)
    try:
        ev = json.loads(raw.decode('utf-8'), object_pairs_hook=_reject, parse_constant=_no_nan)
    except (json.JSONDecodeError, ValueError, UnicodeDecodeError):
        return False, False, 'PARSE_ERROR'
    return ev, False, ''


def _executor_url(cfg):
    url = cfg.get('executor_url', '')
    if not url:
        return None, 'NO_EXECUTOR_URL'
    try:
        p = urllib.parse.urlparse(url)
    except Exception:
        return None, 'BAD_URL'
    if p.scheme not in ('http', 'https'):
        return None, 'BAD_SCHEME'
    if p.username or p.password:
        return None, 'USERINFO_FORBIDDEN'
    if p.fragment:
        return None, 'FRAGMENT_FORBIDDEN'
    if p.query:
        return None, 'QUERY_FORBIDDEN'
    host = p.hostname
    if not host:
        return None, 'NO_HOST'
    if p.scheme == 'https':
        pass
    elif host == 'localhost':
        pass
    else:
        try:
            if not ipaddress.ip_address(host).is_loopback:
                return None, 'NON_LOOPBACK_HTTP'
        except ValueError:
            return None, 'BAD_HOST'
    return url, ''


def _call_executor(cfg, snap, profile, vtype):
    url, err = _executor_url(cfg)
    if err:
        return False, True, err
    token = os.environ.get('REVIEW_EXECUTOR_TOKEN', '')
    if not token:
        return False, False, 'NO_EXECUTOR_TOKEN'
    if not all(32 <= ord(c) < 127 for c in token):
        return False, False, 'BAD_TOKEN'
    body = json.dumps({
        'project': cfg['project'],
        'revision_sha': snap['revision_sha'],
        'base_sha': snap['base_sha'],
        'profile': profile,
        'type': vtype,
    }, sort_keys=True).encode('utf-8')
    idem = hashlib.sha256(body).hexdigest()
    req = urllib.request.Request(url, data=body, method='POST')
    req.add_header('Content-Type', 'application/json')
    req.add_header('Authorization', f'Bearer {token}')
    req.add_header('Idempotency-Key', idem)
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    ctx = ssl.create_default_context()
    opener = urllib.request.build_opener(
        _NoRedirect,
        urllib.request.HTTPHandler(),
        urllib.request.HTTPSHandler(context=ctx),
    )
    opener.addheaders = []
    try:
        resp = opener.open(req, timeout=_TIMEOUT)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, False, f'HTTP_{e.code}'
        if e.code in (429, 500, 502, 503, 504):
            return False, True, f'HTTP_{e.code}'
        return False, False, f'HTTP_{e.code}'
    except (urllib.error.URLError, OSError):
        return False, True, 'NETWORK_ERROR'
    except Exception:
        return False, True, 'UNKNOWN_ERROR'
    try:
        raw = resp.read(_MAX_CI + 1)
    except Exception:
        return False, True, 'READ_ERROR'
    finally:
        resp.close()
    if len(raw) > _MAX_CI:
        return False, False, 'RESPONSE_TOO_LARGE'
    try:
        ev = json.loads(raw, object_pairs_hook=_reject, parse_constant=_no_nan)
    except (json.JSONDecodeError, ValueError):
        return False, False, 'PARSE_ERROR'
    return ev, False, ''


def verify(cfg, snap):
    try:
        return _verify(cfg, snap)
    except Exception:
        return {'ok': False, 'pending': False, 'reason': 'INTERNAL_ERROR'}


def _verify(cfg, snap):
    if not isinstance(cfg, dict) or not isinstance(snap, dict):
        return {'ok': False, 'pending': False, 'reason': 'INVALID_INPUT'}
    if cfg.get('project') != snap.get('project'):
        return {'ok': False, 'pending': False, 'reason': 'PROJECT_MISMATCH'}
    chg = snap.get('change')
    ps = snap.get('patch_set')
    if not _pos_int(chg) or not _pos_int(ps):
        return {'ok': False, 'pending': False, 'reason': 'INVALID_IDS'}
    if not _sha_ok(snap.get('revision_sha')) or not _sha_ok(snap.get('base_sha')):
        return {'ok': False, 'pending': False, 'reason': 'INVALID_SHA'}
    profile = cfg.get('verify_profile', 'default')
    if not isinstance(profile, str) or not profile:
        return {'ok': False, 'pending': False, 'reason': 'INVALID_PROFILE'}
    req = cfg.get('required_checks')
    if not isinstance(req, list) or not req or not all(isinstance(r, str) and r for r in req):
        return {'ok': False, 'pending': False, 'reason': 'INVALID_REQUIRED_CHECKS'}
    if len(set(req)) != len(req):
        return {'ok': False, 'pending': False, 'reason': 'DUPLICATE_REQUIRED_CHECKS'}
    vtype = cfg.get('verify_type', 'ci')
    if vtype == 'ci':
        ev, pend, reason = _read_ci(cfg, snap)
        if pend:
            return {'ok': False, 'pending': True, 'reason': reason}
        if not reason and ev is False:
            return {'ok': False, 'pending': False, 'reason': reason}
        if reason:
            return {'ok': False, 'pending': False, 'reason': reason}
        ok, reason = _evidence_ok(ev, cfg, snap, profile, req)
        if reason == 'PENDING':
            return {'ok': False, 'pending': True, 'reason': 'PENDING'}
        return {'ok': ok, 'pending': False, 'reason': reason}
    elif vtype in ('vm', 'docker'):
        ev, pend, reason = _call_executor(cfg, snap, profile, vtype)
        if pend:
            return {'ok': False, 'pending': True, 'reason': reason}
        if reason:
            return {'ok': False, 'pending': False, 'reason': reason}
        ok, reason = _evidence_ok(ev, cfg, snap, profile, req)
        if reason == 'PENDING':
            return {'ok': False, 'pending': True, 'reason': 'PENDING'}
        return {'ok': ok, 'pending': False, 'reason': reason}
    else:
        return {'ok': False, 'pending': False, 'reason': 'UNKNOWN_VERIFY_TYPE'}
