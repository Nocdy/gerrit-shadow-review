"""Safe reader for slow OpenAI Chat Completions SSE gateways."""

from __future__ import annotations

import json
import time
from typing import Any


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Object hook that rejects duplicate JSON keys."""
    seen: set[str] = set()
    for key, _ in pairs:
        if key in seen:
            raise ValueError("duplicate JSON field")
        seen.add(key)
    return dict(pairs)


def _reject_constant(value: str) -> None:
    """Constant hook that rejects NaN, Infinity, -Infinity."""
    raise ValueError("non-finite JSON constant")


def _parse_json(raw: str) -> Any:
    """Parse JSON with strict duplicate-key and non-finite rejection."""
    try:
        return json.loads(
            raw,
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except ValueError as exc:
        if "duplicate JSON field" in str(exc) or "non-finite JSON constant" in str(exc):
            raise
        raise ValueError("malformed JSON in SSE event") from exc


def _check_deadline(deadline: float | None) -> None:
    """Raise TimeoutError if the absolute deadline has passed."""
    if deadline is not None and time.time() >= deadline:
        raise TimeoutError("stream read deadline exceeded")


def _decode_line(raw: bytes) -> str:
    """Decode bytes as strict UTF-8, stripping trailing CR/LF."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("invalid UTF-8 in stream")
    if text.endswith("\n"):
        text = text[:-1]
    if text.endswith("\r"):
        text = text[:-1]
    return text


def _validate_delta(delta: Any) -> str | None:
    """Validate a single SSE delta object; return content or None."""
    if not isinstance(delta, dict):
        raise ValueError("delta is not an object")

    # Reject tool_calls
    if "tool_calls" in delta:
        tc = delta["tool_calls"]
        if tc is not None and tc != []:
            raise ValueError("tool_calls not allowed")

    # Reject function_call
    if "function_call" in delta:
        fc = delta["function_call"]
        if fc is not None and fc != {}:
            raise ValueError("function_call not allowed")

    # Reject refusal
    if "refusal" in delta:
        ref = delta["refusal"]
        if ref is not None and ref != "":
            raise ValueError("refusal not allowed")

    # Validate role
    role = delta.get("role")
    if role is not None and role != "assistant":
        raise ValueError("unexpected role in delta")

    # Extract content
    content = delta.get("content")
    if content is not None and not isinstance(content, str):
        raise ValueError("delta content is not a string")

    return content


def read_stream(
    response: Any,
    deadline: float | None,
    limit: int,
) -> dict[str, Any]:
    """
    Read an OpenAI Chat Completions SSE stream safely.

    Parameters
    ----------
    response:
        An HTTP response object supporting ``readline(n)``.
    deadline:
        Absolute Unix timestamp (seconds) after which reading is aborted.
    limit:
        Maximum total input bytes to consume.

    Returns
    -------
    dict
        An envelope equivalent to a non-streaming response with a single
        choice, ``finish_reason='stop'``, ``role='assistant'``, and
        ``content`` set to the concatenated raw model JSON string.

    Raises
    ------
    TimeoutError
        If *deadline* is exceeded or a network read fails.
    OSError
        If the underlying read raises an OS-level error.
    ValueError
        On malformed data, budget exceeded, missing stop, or other
        protocol violations.  Error messages never contain response
        bodies or credentials.
    """
    content_parts: list[str] = []
    stop_seen = False
    done_seen = False
    total_bytes = 0

    while not done_seen:
        _check_deadline(deadline)

        # Read one line; never allow unbounded reads.
        try:
            raw = response.readline(limit - total_bytes + 1)
        except OSError:
            raise
        except Exception:
            raise OSError("stream read failed")

        if not raw:
            # EOF before [DONE] — transient, caller may retry
            raise OSError("stream ended before [DONE]")

        line_len = len(raw)
        total_bytes += line_len
        if total_bytes > limit:
            raise ValueError("stream byte limit exceeded")

        _check_deadline(deadline)

        line = _decode_line(raw)

        # Skip empty lines (SSE event separators)
        if not line:
            continue

        # Skip heartbeat / comment lines (start with colon)
        if line.startswith(":"):
            continue

        # Must be a data line
        if not line.startswith("data:"):
            raise ValueError("unexpected SSE line")

        # Extract payload after "data:"
        payload = line[5:]
        if payload.startswith(" "):
            payload = payload[1:]

        # --- [DONE] sentinel ---
        if payload == "[DONE]":
            if not stop_seen:
                raise ValueError("stream ended without stop")
            done_seen = True
            break

        # --- JSON data event ---
        if not payload:
            raise ValueError("empty data payload")

        event = _parse_json(payload)

        if not isinstance(event, dict):
            raise ValueError("SSE event is not a JSON object")

        # Allow a final usage-only block after stop
        if stop_seen:
            choices = event.get("choices")
            if choices == [] and "usage" in event:
                continue
            raise ValueError("unexpected event after stop")

        choices = event.get("choices")
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError("expected exactly one choice")

        choice = choices[0]
        if not isinstance(choice, dict):
            raise ValueError("choice is not an object")

        # Validate index
        index = choice.get("index")
        if type(index) is not int or index != 0:
            raise ValueError("choice index must be 0")

        # Validate delta
        delta = choice.get("delta")
        content = _validate_delta(delta)

        # Accumulate content before tracking stop
        if content is not None:
            if stop_seen:
                raise ValueError("content after stop")
            content_parts.append(content)

        # Validate finish_reason
        finish_reason = choice.get("finish_reason")
        if finish_reason is not None:
            if finish_reason != "stop":
                raise ValueError("finish_reason must be stop")
            if stop_seen:
                raise ValueError("duplicate stop")
            stop_seen = True

    # Final validations
    if not stop_seen:
        raise ValueError("stream ended without stop")
    if not done_seen:
        raise ValueError("stream ended without [DONE]")
    if not content_parts or not "".join(content_parts).strip():
        raise ValueError("empty content")

    return {
        "choices": [
            {
                "finish_reason": "stop",
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "".join(content_parts),
                },
            }
        ],
    }
