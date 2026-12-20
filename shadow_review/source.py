"""Source adapters for shadow review: fixture and Gerrit REST."""

import json
import re
import urllib.error
import urllib.parse
import urllib.request

_GERRIT_HPM = b")]}'"
_MAX_BYTES = 10 * 1024 * 1024
_TIMEOUT = 30
_SKIP_FILES = frozenset({"/COMMIT_MSG", "/MERGE_LIST"})
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_LINE_KEY_RE = re.compile(r"^[1-9][0-9]*$")


def _reject_duplicates(pairs):
    seen = set()
    for key, _ in pairs:
        if key in seen:
            raise ValueError(f"Duplicate JSON key: {key}")
        seen.add(key)
    return dict(pairs)


def _no_redirect(req):
    class _Handler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise ValueError(f"Redirect blocked: {code}")
    opener = urllib.request.build_opener(_Handler)
    return opener.open(req, timeout=_TIMEOUT)


def _fetch(url):
    req = urllib.request.Request(url, method="GET")
    try:
        with _no_redirect(req) as resp:
            raw = resp.read(_MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise ValueError(f"HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise ValueError(f"Request failed for {url}: {exc.reason}") from exc
    if len(raw) > _MAX_BYTES:
        raise ValueError("Response exceeds read limit")
    return raw


def _parse_gerrit_json(raw):
    if not raw.startswith(_GERRIT_HPM):
        raise ValueError("Missing Gerrit anti-hijack prefix")
    body = raw[len(_GERRIT_HPM):]
    if body.startswith(b"\n"):
        body = body[1:]
    try:
        return json.loads(body, object_pairs_hook=_reject_duplicates)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"Invalid JSON: {exc}") from exc


def _require_sha(value, label):
    if not isinstance(value, str) or not _SHA_RE.match(value):
        raise ValueError(f"Invalid {label}")
    return value


def _require_positive_int(value, label):
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"Invalid {label}")
    return value


def _require_str(value, label):
    if not isinstance(value, str) or not value:
        raise ValueError(f"Invalid {label}")
    return value


def _extract_uploader(rev):
    uploader = rev.get("uploader")
    if not isinstance(uploader, dict):
        return None
    aid = uploader.get("_account_id")
    if not isinstance(aid, int) or isinstance(aid, bool) or aid <= 0:
        return None
    return aid


def _extract_base_sha(rev):
    commit = rev.get("commit")
    if not isinstance(commit, dict):
        raise ValueError("Missing commit in revision")
    parents = commit.get("parents")
    if not isinstance(parents, list) or len(parents) != 1:
        raise ValueError("Expected exactly one parent commit")
    parent = parents[0]
    if not isinstance(parent, dict):
        raise ValueError("Invalid parent entry")
    return _require_sha(parent.get("commit"), "base_sha")


def _parse_diff_content(content):
    lines = {}
    new_line = 0
    if not isinstance(content, list):
        raise ValueError("Invalid diff content")
    for chunk in content:
        if not isinstance(chunk, dict):
            raise ValueError("Invalid diff chunk")
        ab = chunk.get("ab")
        a = chunk.get("a")
        b = chunk.get("b")
        for side in (ab, a, b):
            if side is not None and not isinstance(side, list):
                raise ValueError("Diff side is not a list")
            if side is not None:
                for item in side:
                    if not isinstance(item, str):
                        raise ValueError("Non-string in diff side")
        has_ab = bool(ab)
        has_a = bool(a)
        has_b = bool(b)
        if has_ab and (has_a or has_b):
            raise ValueError("Context mixed with modifications in diff chunk")
        if not has_ab and not has_a and not has_b:
            raise ValueError("Empty or unknown diff chunk")
        if has_ab:
            new_line += len(ab)
        if has_b:
            for text in b:
                new_line += 1
                lines[str(new_line)] = text
    return lines


def _validate_lines(lines):
    for file_path, file_lines in lines.items():
        if not file_lines:
            raise ValueError(f"No reviewable lines for {file_path}")
        for line_no_str, text in file_lines.items():
            if not _LINE_KEY_RE.match(line_no_str):
                raise ValueError(f"Invalid line number key: {line_no_str}")
            if not isinstance(text, str):
                raise ValueError(f"Line content not a string in {file_path}")
            if "\n" in text or "\r" in text:
                raise ValueError(f"Embedded newline in {file_path}")


def load_fixture(path):
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh, object_pairs_hook=_reject_duplicates)
    if not isinstance(data, dict):
        raise ValueError("Fixture root is not an object")
    instance = _require_str(data.get("instance"), "instance")
    project = _require_str(data.get("project"), "project")
    change = _require_positive_int(data.get("change"), "change")
    patch_set = _require_positive_int(data.get("patch_set"), "patch_set")
    revision_sha = _require_sha(data.get("revision_sha"), "revision_sha")
    base_sha = _require_sha(data.get("base_sha"), "base_sha")
    branch = _require_str(data.get("branch"), "branch")
    uploader_id = data.get("uploader_id")
    if uploader_id is not None:
        if not isinstance(uploader_id, int) or isinstance(uploader_id, bool) or uploader_id <= 0:
            uploader_id = None
    raw_lines = data.get("lines")
    if not isinstance(raw_lines, dict):
        raise ValueError("lines is not an object")
    lines = {}
    for file_path, file_lines in raw_lines.items():
        file_path = _require_str(file_path, "file path")
        if not isinstance(file_lines, dict):
            raise ValueError(f"lines for {file_path} is not an object")
        parsed = {}
        for line_no_str, text in file_lines.items():
            if not isinstance(line_no_str, str):
                raise ValueError(f"Line number key not a string: {line_no_str}")
            if not _LINE_KEY_RE.match(line_no_str):
                raise ValueError(f"Invalid line number: {line_no_str}")
            if not isinstance(text, str):
                raise ValueError(f"Line content not a string in {file_path}")
            if "\n" in text or "\r" in text:
                raise ValueError(f"Embedded newline in {file_path}")
            parsed[line_no_str] = text
        lines[file_path] = parsed
    _validate_lines(lines)
    return {
        "instance": instance,
        "project": project,
        "change": change,
        "patch_set": patch_set,
        "revision_sha": revision_sha,
        "base_sha": base_sha,
        "branch": branch,
        "uploader_id": uploader_id,
        "lines": lines,
    }


def load_gerrit(base_url, change):
    parsed_url = urllib.parse.urlparse(base_url)
    if parsed_url.scheme not in ("http", "https"):
        raise ValueError("Only HTTP(S) URLs allowed")
    if parsed_url.username or parsed_url.password:
        raise ValueError("Credentials in URL not allowed")
    base = base_url.rstrip("/")
    change_num = int(change)
    detail_url = (
        f"{base}/changes/{change_num}/detail"
        "?o=CURRENT_REVISION&o=CURRENT_COMMIT"
    )
    raw = _fetch(detail_url)
    detail = _parse_gerrit_json(raw)
    if not isinstance(detail, dict):
        raise ValueError("Detail response is not an object")

    if detail.get("_number") is not None:
        if _require_positive_int(detail["_number"], "_number") != change_num:
            raise ValueError("Change number mismatch")
    if detail.get("status") != "NEW":
        raise ValueError("Change is not NEW")
    if detail.get("work_in_progress"):
        raise ValueError("Change is work in progress")

    project = _require_str(detail.get("project"), "project")
    branch = _require_str(detail.get("branch"), "branch")
    current_revision = _require_sha(
        detail.get("current_revision"), "current_revision"
    )
    revisions = detail.get("revisions")
    if not isinstance(revisions, dict):
        raise ValueError("Missing or invalid revisions")
    rev = revisions.get(current_revision)
    if not isinstance(rev, dict):
        raise ValueError("Current revision not found in revisions")

    patch_set = _require_positive_int(rev.get("_number"), "patch_set")
    uploader_id = _extract_uploader(rev)
    base_sha = _extract_base_sha(rev)

    encoded_rev = urllib.parse.quote(current_revision, safe="")
    files_url = (
        f"{base}/changes/{change_num}/revisions"
        f"/{encoded_rev}/files/"
    )
    raw_files = _fetch(files_url)
    file_list = _parse_gerrit_json(raw_files)
    if not isinstance(file_list, dict):
        raise ValueError("File list response is not an object")

    lines = {}
    for file_path in file_list:
        if file_path in _SKIP_FILES:
            continue
        meta = file_list[file_path]
        if not isinstance(meta, dict):
            raise ValueError(f"Invalid file metadata for {file_path}")
        if meta.get("binary"):
            raise ValueError(f"Binary file not supported: {file_path}")
        if meta.get("truncated"):
            raise ValueError(f"Truncated diff for {file_path}")
        if meta.get("skip_diff"):
            raise ValueError(f"Skipped diff for {file_path}")
        encoded_path = urllib.parse.quote(file_path, safe="")
        diff_url = (
            f"{base}/changes/{change_num}/revisions"
            f"/{encoded_rev}/files/{encoded_path}/diff"
        )
        raw_diff = _fetch(diff_url)
        diff_data = _parse_gerrit_json(raw_diff)
        if not isinstance(diff_data, dict):
            raise ValueError(f"Diff response not an object for {file_path}")
        if diff_data.get("_more_files"):
            raise ValueError(f"More files flag for {file_path}")
        content = diff_data.get("content")
        if content is None:
            raise ValueError(f"Missing diff content for {file_path}")
        parsed = _parse_diff_content(content)
        if not parsed:
            raise ValueError(f"No reviewable lines for {file_path}")
        lines[file_path] = parsed

    if not lines:
        raise ValueError("No reviewable files found")

    return {
        "instance": base,
        "project": project,
        "change": change_num,
        "patch_set": patch_set,
        "revision_sha": current_revision,
        "base_sha": base_sha,
        "branch": branch,
        "uploader_id": uploader_id,
        "lines": lines,
    }
