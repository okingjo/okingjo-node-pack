"""Parser for the structured prompt batch format (relaxed JSON).

Design rules
- One format only: JSON. The file extension does not matter (.json / .txt / .yaml).
- Tolerant: whole-line // and # comments, trailing commas, unescaped \\( \\) and a
  missing outer brace are all accepted.
- Never rewrites prompt text: values are only trimmed at the edges.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any

_ALLOWED_ESC = set('"\\/bfnrtu')
_KEY_ALIASES = {
    "positive": ("positive", "pos", "prompt"),
    "negative": ("negative", "neg"),
}


# --------------------------------------------------------------------------- #
# relaxed JSON
# --------------------------------------------------------------------------- #
def _fix_escapes(text: str) -> str:
    """Double up illegal JSON escapes (typically \\( \\) ) without changing the value."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            if nxt in _ALLOWED_ESC:
                out.append(text[i:i + 2])
            else:
                out.append("\\\\" + nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_comments(text: str) -> str:
    """Drop whole-line # / // comments; inline ones stay so prompt text is never touched."""
    kept = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("#") or stripped.startswith("//"):
            continue
        kept.append(line)
    return "\n".join(kept)


def _strip_trailing_commas(text: str) -> str:
    return re.sub(r",(\s*[}\]])", r"\1", text)


def loads_relaxed(raw: str | bytes) -> Any:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig")
    base = _strip_comments(raw.lstrip("\ufeff"))

    candidates: list[str] = []
    for text in (base, _strip_trailing_commas(base), _fix_escapes(_strip_trailing_commas(base))):
        if text not in candidates:
            candidates.append(text)
    # allow a missing outer brace
    for text in list(candidates):
        stripped = text.lstrip()
        if stripped and not stripped.startswith(("{", "[")):
            wrapped = _strip_trailing_commas("{" + text.strip() + "}")
            if wrapped not in candidates:
                candidates.append(wrapped)

    last_err: json.JSONDecodeError | None = None
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError as err:
            last_err = err
    err = last_err
    if err is None:
        raise ValueError("JSON parse error: empty document")
    raise ValueError(
        f"JSON parse error: {err.msg} (line {err.lineno}, column {err.colno})"
    ) from None


# --------------------------------------------------------------------------- #
# normalisation
# --------------------------------------------------------------------------- #
def _pick(data: dict, field: str) -> Any:
    for key in _KEY_ALIASES[field]:
        if key in data and data[key] is not None:
            return data[key]
    return None


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _clean(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return value.strip().strip(",").strip()


def _join(*parts: str) -> str:
    return ", ".join(part.strip(" ,") for part in parts if part and part.strip(" ,"))


def _parse_size(value: Any) -> tuple[int | None, int | None]:
    """Accepts "1024x1536" / "1024*1536" / "1024 1536" / [1024, 1536]."""
    if value is None:
        return None, None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return int(value[0]), int(value[1])
        except (TypeError, ValueError):
            return None, None
    match = re.match(r"^\s*(\d+)\s*[xX*,;: ]\s*(\d+)\s*$", str(value))
    if match:
        return int(match.group(1)), int(match.group(2))
    return None, None


def _int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _build_item(inherited: dict, raw: Any, group_index: int, item_index: int,
                group_name: str) -> dict:
    """Merge one raw entry with the inherited defaults."""
    if isinstance(raw, str):
        entry = {"positive": raw}
    elif isinstance(raw, dict):
        entry = dict(raw)
    else:
        raise ValueError(
            f"group {group_index + 1} item {item_index + 1} is neither a string nor an object: {raw!r}"
        )

    positive_value = _pick(entry, "positive")
    negative_value = _pick(entry, "negative")
    positive_value = inherited.get("positive") if positive_value is None else positive_value
    negative_value = inherited.get("negative") if negative_value is None else negative_value

    width, height = _parse_size(entry.get("size", inherited.get("size")))
    if width is None:
        width = _int_or_none(entry.get("width", inherited.get("width")))
    if height is None:
        height = _int_or_none(entry.get("height", inherited.get("height")))

    steps = _int_or_none(entry.get("steps", inherited.get("steps")))
    seed = _int_or_none(entry.get("seed", inherited.get("seed")))

    positive_suffix = entry.get("positive_suffix", inherited.get("positive_suffix"))
    negative_suffix = entry.get("negative_suffix", inherited.get("negative_suffix"))
    positive = _join(
        _clean(inherited.get("positive_prefix")),
        _clean(positive_value),
        _clean(positive_suffix),
    )
    negative = _join(
        _clean(inherited.get("negative_prefix")),
        _clean(negative_value),
        _clean(negative_suffix),
    )

    reserved = {
        "positive", "pos", "prompt", "negative", "neg",
        "steps", "width", "height", "size", "seed",
        "positive_prefix", "positive_suffix", "negative_prefix", "negative_suffix",
        "name", "comment", "note",
    }
    extra = {k: v for k, v in entry.items() if k not in reserved}

    # The anchor is a content hash so a cursor survives items being inserted or moved.
    digest = hashlib.sha1((positive + "\u0000" + negative).encode("utf-8")).hexdigest()[:12]

    return {
        "positive": positive,
        "negative": negative,
        "steps": steps,
        "width": width,
        "height": height,
        "seed": seed,
        "extra": extra,
        "group_index": group_index,
        "group_name": group_name,
        "item_index": item_index,
        "anchor": digest,
    }


def normalize(data: Any) -> dict:
    """Anything acceptable -> {"defaults": {...}, "groups": [{name, defaults, items[]}]}."""
    if isinstance(data, list):
        data = {"groups": [{"name": "Group 1", "items": data}]}
    if not isinstance(data, dict):
        raise ValueError("top level must be an array or an object")

    if isinstance(data.get("groups"), list):
        raw_groups = data["groups"]
    elif isinstance(data.get("items"), list):
        raw_groups = [{"name": data.get("name") or "Group 1", "items": data["items"]}]
    elif _pick(data, "positive") is not None or _pick(data, "negative") is not None:
        raw_groups = [{"name": data.get("name") or "Group 1", "items": [data]}]
    else:
        raise ValueError("no 'groups' / 'items' array and not a single prompt")

    file_defaults = _as_dict(data.get("defaults"))
    groups: list[dict] = []
    for gi, group in enumerate(raw_groups):
        if isinstance(group, list):
            group = {"items": group}
        if not isinstance(group, dict):
            raise ValueError(f"group {gi + 1} is not an object")
        name = str(group.get("name") or f"Group {gi + 1}")
        defaults = dict(file_defaults)
        defaults.update(_as_dict(group.get("defaults")))
        raw_items = group.get("items")
        if raw_items is None:
            raw_items = [{}] if _pick(group, "positive") is not None else []
        if not isinstance(raw_items, list):
            raw_items = [raw_items]
        items = [
            _build_item(defaults, raw, gi, ii, name) for ii, raw in enumerate(raw_items)
        ]
        groups.append({"name": name, "defaults": defaults, "items": items})

    if not any(group["items"] for group in groups):
        raise ValueError("every group is empty")
    return {"defaults": file_defaults, "groups": groups}


# --------------------------------------------------------------------------- #
# public helpers
# --------------------------------------------------------------------------- #
def resolve_path(path: str, input_dir: str | None = None) -> str:
    """Absolute path first, then relative to the ComfyUI input dir, then to the cwd."""
    candidate = (path or "").strip().strip('"').strip("'")
    if not candidate:
        return ""
    candidate = os.path.expanduser(candidate)
    if os.path.isabs(candidate) and os.path.exists(candidate):
        return candidate
    attempts = []
    if input_dir:
        attempts.append(os.path.join(input_dir, candidate))
    attempts.append(os.path.abspath(candidate))
    for attempt in attempts:
        if os.path.exists(attempt):
            return attempt
    return ""


def _looks_like_json(blob: bytes) -> bool:
    text = blob.decode("utf-8-sig", errors="replace").lstrip("\ufeff \t\r\n")
    return text.startswith(("{", "["))


def parse_bytes(blob: bytes, name: str = "") -> dict:
    """Parse raw file bytes.

    Two accepted shapes, picked by the first non-blank character:
    - ``{`` / ``[``  -> relaxed JSON (groups + items)
    - anything else  -> plain text, one prompt per line, blank lines skipped
    """
    if _looks_like_json(blob):
        return normalize(loads_relaxed(blob))
    return normalize_lines(blob, name)


def normalize_lines(blob: bytes, name: str = "") -> dict:
    """Plain-text batch file -> one group holding every non-blank line."""
    text = blob.decode("utf-8-sig", errors="replace")
    prompts = [line.strip() for line in text.splitlines() if line.strip()]
    if not prompts:
        raise ValueError("no prompt lines found (empty file?)")
    stem = os.path.splitext(os.path.basename(name))[0] if name else ""
    group_name = (stem or "lines")[:60]
    return normalize({"groups": [{"name": group_name, "items": prompts}]})


def parse_file(path: str, input_dir: str | None = None) -> dict:
    resolved = resolve_path(path, input_dir)
    if not resolved:
        raise FileNotFoundError(f"file not found: {path}")
    with open(resolved, "rb") as fh:
        blob = fh.read()
    doc = parse_bytes(blob, resolved)
    doc["path"] = resolved
    doc["hash"] = hashlib.sha1(blob).hexdigest()[:12]
    doc["stat"] = os.stat(resolved)
    return doc


def select_groups(groups: list[dict], spec: str | None) -> list[int]:
    """'all' / '1,3' / '-2' / 'group name' can be mixed."""
    spec = (spec or "").strip()
    if not spec or spec.lower() in {"all", "*"}:
        return list(range(len(groups)))
    include: list[int] = []
    exclude: list[int] = []
    for token in [t for t in re.split(r"[,;，、\s]+", spec) if t]:
        negative = token[0] in "-!"
        body = token.lstrip("-!").strip()
        if not body:
            continue
        if body.isdigit():
            matches = [int(body) - 1]
        else:
            matches = [i for i, group in enumerate(groups) if group["name"] == body]
            if not matches:
                matches = [i for i, group in enumerate(groups) if body in group["name"]]
        (exclude if negative else include).extend(matches)
    chosen = include if include else list(range(len(groups)))
    return sorted({i for i in chosen if 0 <= i < len(groups)} - set(exclude))


def flatten(doc: dict, selection: list[int]) -> list[dict]:
    out: list[dict] = []
    for gi in selection:
        out.extend(doc["groups"][gi]["items"])
    return out


def describe(doc: dict) -> list[dict]:
    return [
        {"index": i + 1, "name": group["name"], "count": len(group["items"])}
        for i, group in enumerate(doc["groups"])
    ]