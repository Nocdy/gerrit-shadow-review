"""Gerrit REST client for shadow_review — read-only snapshot and pagination."""
import re
from urllib.parse import quote

from .wire import Wire
from .source import _parse_diff_content

_SHA = re.compile(r'[0-9a-f]{40}')
_CHANGE = re.compile(r'^[1-9][0-9]*$')
_SKIP = frozenset({'/COMMIT_MSG', '/MERGE_LIST'})

_VALID_STATUS = frozenset({'NEW', 'MERGED', 'ABANDONED'})


def _is_str(v):
    return isinstance(v, str)


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_sha(v):
    return isinstance(v, str) and bool(_SHA.fullmatch(v))


def _is_pos_int(v):
    return _is_int(v) and v > 0


def _safe_url(url):
    """Return URL with credentials stripped, or None if unsafe."""
    if not isinstance(url, str):
        return None
    m = re.match(r'^(https?)://([^@]+)@(.+)$', url)
    if m:
        return f'{m.group(1)}://{m.group(3)}'
    return url


class Gerrit(Wire):
    """Gerrit client: changes() pagination and snapshot(change) detail."""

    def __init__(self, cfg):
        super().__init__(cfg)
        self._label = cfg.get('approval_label', 'Code-Review')
        if self._label == 'Code-Review':
            self._label_val = 2
        elif self._label == 'AI-Review':
            self._label_val = 1
        else:
            raise ValueError(f'unsupported approval_label: {self._label}')
        self._reviewers = frozenset(cfg.get('reviewers', []))
        self._max_files = cfg.get('max_files', 200)
        self._max_lines = cfg.get('max_lines', 5000)

    # ------------------------------------------------------------------
    # changes() – paginated integer change list for cfg.project
    # ------------------------------------------------------------------
    def changes(self):
        """Return list of integer change numbers for the configured project."""
        result = []
        seen = set()
        start = 0
        page_size = 100
        max_pages = 50

        for page_idx in range(max_pages):
            params = [
                ('q', f'project:{self.cfg["project"]} status:open'),
                ('n', str(page_size)),
                ('S', str(start)),
            ]
            data = self._read('/changes/', params=params)

            if not isinstance(data, list):
                raise RuntimeError('changes: non-list response')

            if not data:
                break

            for item in data:
                if not isinstance(item, dict):
                    raise RuntimeError('changes: non-dict item in page')
                num = item.get('_number')
                if not _is_pos_int(num):
                    raise RuntimeError('changes: invalid _number in page')
                proj = item.get('project')
                if proj != self.cfg['project']:
                    raise RuntimeError('changes: cross-repo change in page')
                if num in seen:
                    raise RuntimeError('changes: duplicate change across pages')
                seen.add(num)
                result.append(num)

            last = data[-1]
            more = last.get('_more_changes', False)
            if not isinstance(more, bool):
                raise RuntimeError('changes: _more_changes is not bool')
            start += len(data)
            if not more:
                break
        else:
            raise RuntimeError('changes: exceeded max pages')

        return result

    # ------------------------------------------------------------------
    # snapshot(change) – full detail snapshot for a single change
    # ------------------------------------------------------------------
    def snapshot(self, change):
        """Build a snap dict for the given integer change number."""
        if not _is_pos_int(change):
            raise ValueError('change must be a positive integer')

        opts = [
            ('o', 'CURRENT_REVISION'),
            ('o', 'CURRENT_COMMIT'),
            ('o', 'DETAILED_ACCOUNTS'),
            ('o', 'DETAILED_LABELS'),
            ('o', 'SUBMIT_REQUIREMENTS'),
            ('o', 'SUBMITTABLE'),
            ('o', 'CURRENT_ACTIONS'),
            ('o', 'MESSAGES'),
        ]
        detail = self._read(f'/changes/{change}/detail', params=opts)
        if not isinstance(detail, dict):
            raise ValueError('invalid detail response')

        # Validate project
        if detail.get('project') != self.cfg['project']:
            raise ValueError('project mismatch')

        # Validate change number
        if detail.get('_number') != change:
            raise ValueError('change number mismatch')

        # Extract status — must be explicit enum
        status = detail.get('status')
        if not _is_str(status) or status not in _VALID_STATUS:
            raise ValueError('invalid or missing status')

        # WIP flag — must be bool or absent
        wip = detail.get('work_in_progress', False)
        if not isinstance(wip, bool):
            raise ValueError('work_in_progress must be bool')

        # Branch — non-empty string
        branch = detail.get('branch')
        if not _is_str(branch) or not branch:
            raise ValueError('invalid branch')

        # Current revision — full lowercase SHA
        current_rev_sha = detail.get('current_revision')
        if not _is_sha(current_rev_sha):
            raise ValueError('invalid current_revision')

        # Revisions dict
        revisions = detail.get('revisions')
        if not isinstance(revisions, dict):
            raise ValueError('invalid revisions')
        rev = revisions.get(current_rev_sha)
        if not isinstance(rev, dict):
            raise ValueError('revision not found for current_revision')

        # Uploader — from rev.commit.uploader._account_id
        uploader_id = None
        commit = rev.get('commit')
        if not isinstance(commit, dict):
            raise ValueError('invalid commit')
        uploader_info = rev.get('uploader')
        if isinstance(uploader_info, dict):
            uid = uploader_info.get('_account_id')
            if _is_pos_int(uid):
                uploader_id = uid

        # Parent SHA — exactly one parent
        parents = commit.get('parents')
        if not isinstance(parents, list) or len(parents) != 1:
            raise ValueError('expected exactly one parent')
        parent_entry = parents[0]
        if not isinstance(parent_entry, dict):
            raise ValueError('invalid parent entry')
        parent_commit = parent_entry.get('commit')
        if not _is_sha(parent_commit):
            raise ValueError('invalid parent commit SHA')
        parent_sha = parent_commit

        # Base SHA from branch — ref must be refs/heads/{branch}
        base_sha = ''
        try:
            br_data = self._read(
                f'/projects/{quote(self.cfg["project"], safe="")}'
                f'/branches/{quote(branch, safe="")}'
            )
            if isinstance(br_data, dict):
                br_ref = br_data.get('ref')
                if br_ref == f'refs/heads/{branch}':
                    rev_val = br_data.get('revision', '')
                    if _is_sha(rev_val):
                        base_sha = rev_val
        except Exception:
            pass

        # Revision number — must be positive int, not bool
        rev_number = rev.get('_number')
        if not _is_pos_int(rev_number):
            raise ValueError('invalid revision _number')

        # Submittable — strict bool
        submittable = detail.get('submittable')
        if submittable is not True and submittable is not False:
            submittable = False

        # Mergeable — strict bool; may need separate fetch
        mergeable = detail.get('mergeable')
        if mergeable is not True and mergeable is not False:
            try:
                mg_data = self._read(
                    f'/changes/{change}/revisions/{current_rev_sha}/mergeable'
                )
                if isinstance(mg_data, dict):
                    mergeable = mg_data.get('mergeable')
            except Exception:
                pass
        if mergeable is not True and mergeable is not False:
            mergeable = False

        blocked = False

        # Labels analysis
        labels = detail.get('labels')
        if not isinstance(labels, dict):
            blocked = True
            labels = {}
        can_vote = False
        ai_vote = False
        self_account_id = None
        only_ai_missing = False

        label_info = labels.get(self._label)
        if not isinstance(label_info, dict):
            blocked = True
            label_info = {}
        all_votes = label_info.get('all')
        if not isinstance(all_votes, list):
            blocked = True
            all_votes = []
        for _v in all_votes:
            if isinstance(_v, dict) and 'value' in _v:
                _val = _v['value']
                if not _is_int(_val) or _val < 0:
                    blocked = True
                    break

        # Determine self account from /accounts/self — never use uploader
        try:
            acct_data = self._read('/accounts/self')
            if isinstance(acct_data, dict):
                aid = acct_data.get('_account_id')
                if _is_pos_int(aid):
                    self_account_id = aid
        except Exception:
            pass

        # Check if our vote exists — only for self_account_id
        if self_account_id is not None:
            for vote in all_votes:
                if not isinstance(vote, dict):
                    continue
                vid = vote.get('_account_id')
                val = vote.get('value')
                if not isinstance(vid, bool) and vid == self_account_id and _is_int(val) and val == self._label_val:
                    v_rn = vote.get('_revision_number')
                    if v_rn is not None and (not _is_pos_int(v_rn) or v_rn != rev_number):
                        pass
                    elif vote.get('copied') is True:
                        pass
                    else:
                        ai_vote = True
                        break

        # Check permitted_labels for can_vote
        permitted = detail.get('permitted_labels', {})
        if isinstance(permitted, dict):
            label_perms = permitted.get(self._label, [])
            if isinstance(label_perms, list):
                target_str = f'+{self._label_val}'
                if target_str in label_perms:
                    can_vote = True
        if self_account_id is None:
            can_vote = False
            ai_vote = False
        if not base_sha:
            complete = False

        # Submit requirements analysis
        submit_reqs = detail.get('submit_requirements')

        # Check unresolved comments — missing or non-int is blocked
        unresolved_count = detail.get('unresolved_comment_count')
        if unresolved_count is None or not _is_int(unresolved_count) or unresolved_count < 0:
            blocked = True
        elif unresolved_count > 0:
            blocked = True

        # Check for human negative votes
        for lbl_name, lbl_data in labels.items():
            if not isinstance(lbl_data, dict):
                blocked = True
                break
            all_v = lbl_data.get('all', [])
            if not isinstance(all_v, list):
                blocked = True
                break
            for vote in all_v:
                if not isinstance(vote, dict):
                    blocked = True
                    break
                val = vote.get('value')
                if _is_int(val) and val < 0:
                    blocked = True
                    break
            if blocked:
                break

        # Check submit requirements status
        unsatisfied_reqs = []
        satisfied_reqs = []
        if not isinstance(submit_reqs, list) or len(submit_reqs) == 0:
            blocked = True
        else:
            for req in submit_reqs:
                if not isinstance(req, dict):
                    blocked = True
                    continue
                status_val = req.get('status', '')
                if status_val == 'SATISFIED':
                    satisfied_reqs.append(req)
                elif status_val == 'UNSATISFIED':
                    unsatisfied_reqs.append(req)
                elif status_val == 'NOT_APPLICABLE':
                    satisfied_reqs.append(req)
                else:
                    blocked = True

        # Check only_ai_missing
        if not blocked and len(unsatisfied_reqs) == 1:
            req = unsatisfied_reqs[0]
            _cfg_ar = self.cfg.get('approval_requirement', '')
            if _cfg_ar and _is_str(_cfg_ar) and req.get('name') != _cfg_ar:
                pass
            else:
                expr_result = req.get('submittability_expression_result')
                if isinstance(expr_result, dict):
                    expr = expr_result.get('expression', '')
                    failing_atoms = expr_result.get('failing_atoms', [])
                    if (isinstance(failing_atoms, list) and len(failing_atoms) == 1
                            and isinstance(expr, str)):
                        atom = failing_atoms[0]
                        if isinstance(atom, str):
                            expected = f'label:{self._label}={self._label_val}'
                            if atom == expected and expr == expected:
                                only_ai_missing = True
                    if (not only_ai_missing and isinstance(expr, str)
                            and isinstance(failing_atoms, list)
                            and len(failing_atoms) == 1
                            and failing_atoms[0] == expr):
                        lv = self._label_val
                        if self._label == 'AI-Review':
                            ok_vals = {'1', '+1'}
                        else:
                            ok_vals = {'2', '+2'}
                        prefix = f'label:{self._label}='
                        if expr.startswith(prefix):
                            v = expr[len(prefix):]
                            if v in ok_vals:
                                only_ai_missing = True
                            elif v == 'MAX':
                                li_vals = label_info.get('values', {})
                                if isinstance(li_vals, dict) and li_vals:
                                    all_ok = True
                                    mx = None
                                    for k2 in li_vals:
                                        try:
                                            iv = int(k2)
                                        except (ValueError, TypeError):
                                            all_ok = False
                                            break
                                        if mx is None or iv > mx:
                                            mx = iv
                                    if all_ok and mx == lv:
                                        only_ai_missing = True

        if unsatisfied_reqs and not only_ai_missing:
            blocked = True

        # Independent check via submitted_together
        independent = False
        submitted_numbers = []
        try:
            st_opts = [('o', 'NON_VISIBLE_CHANGES')]
            st_data = self._read(f'/changes/{change}/submitted_together', params=st_opts)
            if isinstance(st_data, dict):
                vis_changes = st_data.get('changes')
                non_vis = st_data.get('non_visible_changes')
                if (isinstance(vis_changes, list)
                        and _is_int(non_vis) and non_vis == 0):
                    if len(vis_changes) == 0:
                        independent = True
                    elif len(vis_changes) == 1:
                        vc = vis_changes[0]
                        if (isinstance(vc, dict)
                                and vc.get('project') == self.cfg['project']
                                and vc.get('_number') == change):
                            independent = True
                    # Collect member numbers for audit
                    for vc in vis_changes:
                        if isinstance(vc, dict):
                            n = vc.get('_number')
                            if isinstance(n, bool) or not _is_pos_int(n):
                                raise RuntimeError('submitted_together: invalid _number')
                            submitted_numbers.append(n)
        except Exception:
            pass

        # can_submit from current actions
        can_submit = False
        actions = rev.get('actions', {}) if isinstance(rev, dict) else {}
        if isinstance(actions, dict):
            if 'submit' not in actions:
                if self.cfg.get('can_submit_attested') is True:
                    can_submit = True
            else:
                submit_action = actions['submit']
                if isinstance(submit_action, dict):
                    if submit_action.get('enabled') is True:
                        can_submit = True
                else:
                    can_submit = False

        # Diff analysis
        lines = {}
        changed_lines = 0
        removed_lines = 0
        complete = True
        errors = []

        if status == 'NEW' and not wip and current_rev_sha:
            try:
                files_data = self._read(
                    f'/changes/{change}/revisions/{current_rev_sha}/files/'
                )
                if not isinstance(files_data, dict):
                    complete = False
                    errors.append('invalid files response')
                else:
                    file_count = 0
                    for fpath, fmeta in files_data.items():
                        if fpath in _SKIP:
                            continue
                        file_count += 1
                        if file_count > self._max_files:
                            complete = False
                            errors.append('max_files exceeded')
                            break
                        if not isinstance(fmeta, dict):
                            complete = False
                            errors.append(f'bad metadata for {fpath}')
                            continue
                        # Get diff content
                        try:
                            diff_data = self._read(
                                f'/changes/{change}/revisions/{current_rev_sha}/files/'
                                f'{quote(fpath, safe="")}/diff'
                            )
                            if not isinstance(diff_data, dict):
                                complete = False
                                errors.append(f'bad diff format for {fpath}')
                                continue
                            if fmeta.get('binary') or fmeta.get('truncated') or fmeta.get('skip_diff'):
                                complete = False
                                errors.append(f'binary/truncated/skip_diff for {fpath}')
                                continue
                            content = diff_data.get('content')
                            if not isinstance(content, list):
                                complete = False
                                errors.append(f'bad content for {fpath}')
                                continue
                            parsed = _parse_diff_content(content)
                            if not parsed:
                                complete = False
                                errors.append(f'empty parsed content for {fpath}')
                            if isinstance(parsed, dict):
                                for ln, txt in parsed.items():
                                    lines.setdefault(fpath, {})[ln] = txt
                            for chunk in content:
                                if not isinstance(chunk, dict):
                                    complete = False
                                    errors.append(f'bad diff chunk for {fpath}')
                                    continue
                                a_text = chunk.get('a', [])
                                b_text = chunk.get('b', [])
                                if not isinstance(a_text, list) or not isinstance(b_text, list):
                                    complete = False
                                    errors.append(f'bad chunk text for {fpath}')
                                    continue
                                changed_lines += len(a_text) + len(b_text)
                                removed_lines += len(a_text)
                        except Exception:
                            complete = False
                            errors.append(f'diff read error for {fpath}')

                    if changed_lines > self._max_lines:
                        complete = False
                        errors.append('max_lines exceeded')
                    if file_count == 0:
                        complete = False
                        errors.append('empty file list')
            except Exception:
                complete = False
                errors.append('files read error')
        elif status in ('MERGED', 'ABANDONED') or wip:
            # Read-only identity for closed/WIP changes
            complete = False
            errors.append('change not in reviewable state')

        # Build snap
        # Extract build_branch and requirement_id from commit message (audit only)
        _build_branch = ''
        _requirement_id = ''
        _msg = commit.get('message', '') if isinstance(commit, dict) else ''
        if isinstance(_msg, str):
            for _mline in _msg.splitlines():
                _mline = _mline.strip()
                if not _build_branch and _mline.startswith('Build-Branch:'):
                    _bb = _mline[len('Build-Branch:'):].strip()
                    if _bb and all(c.isalnum() or c in './_-+' for c in _bb) and len(_bb) <= 120:
                        _build_branch = _bb
                if not _requirement_id:
                    _m = re.match(r'^Requirement-Id:\s*(.+)$', _mline)
                    if _m:
                        _rid = _m.group(1).strip()
                        if _rid and all(c.isalnum() or c in './_-+' for c in _rid) and len(_rid) <= 120:
                            _requirement_id = _rid
                    if not _requirement_id:
                        _m2 = re.search(r'#xq(\d+)', _mline)
                        if _m2:
                            _requirement_id = _m2.group(0)
                            if len(_requirement_id) > 120:
                                _requirement_id = ''

        if not base_sha:
            complete = False

        snap = {
            'instance': self.base,
            'project': self.cfg['project'],
            'change': change,
            'patch_set': rev_number,
            'revision_sha': current_rev_sha,
            'base_sha': base_sha,
            'branch': branch,
            'uploader_id': uploader_id,
            'lines': lines,
            'parent_sha': parent_sha,
            'status': status,
            'wip': wip,
            'mergeable': mergeable,
            'submittable': submittable,
            'independent': independent,
            'blocked': blocked,
            'ai_vote': ai_vote,
            'can_vote': can_vote,
            'can_submit': can_submit,
            'requirement_id': _requirement_id,
            'build_branch': _build_branch,
            'changed_lines': changed_lines,
            'removed_lines': removed_lines,
            'complete': complete,
            'messages': detail.get('messages', []),
            'configured_label': self._label,
            'self_account_id': self_account_id,
            'only_ai_missing': only_ai_missing,
            'submitted_numbers': submitted_numbers,
            'errors': errors,
        }

        return snap
