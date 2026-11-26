"""结构化 prompt 批量文件的解析器（宽松 JSON）。

设计原则
- 只有一种格式：JSON。文件后缀随意（.json / .txt / .yaml 都按内容解析）。
- 容错：允许 // 与 # 行注释、尾逗号、JSON 里未转义的 \\( \\)、缺最外层花括号。
- 不改写正文：prompt 文本逐字保留，只去掉字段首尾空白。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any

_ALLOWED_ESC = set('"\\/bfnrtu')
_KEY_ALIASES = {
    "positive": ("positive", "pos", "prompt", "正"),
    "negative": ("negative", "neg", "反"),
}


# --------------------------------------------------------------------------- #
# 宽松 JSON
# --------------------------------------------------------------------------- #
def _fix_escapes(text: str) -> str:
    """把 JSON 里非法的转义（典型：\\( \\) ）补成合法转义，值本身不变。"""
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
    """只剥掉整行的 # / // 注释，不动行内内容（避免误伤 prompt 文本）。"""
    kept = []
    for ln in text.splitlines():
        s = ln.lstrip()
        if s.startswith("#") or s.startswith("//"):
            continue
        kept.append(ln)
    return "\n".join(kept)


def _strip_trailing_commas(text: str) -> str:
    return re.sub(r",(\s*[}\]])", r"\1", text)


def loads_relaxed(raw: str | bytes) -> Any:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig")
    base = _strip_comments(raw.lstrip("\ufeff"))

    candidates: list[str] = []
    for t in (base, _strip_trailing_commas(base), _fix_escapes(_strip_trailing_commas(base))):
        if t not in candidates:
            candidates.append(t)
    # 少打字写法：顶层漏了花括号
    for t in list(candidates):
        stripped = t.lstrip()
        if stripped and not stripped.startswith(("{", "[")):
            wrapped = _strip_trailing_commas("{" + t.strip() + "}")
            if wrapped not in candidates:
                candidates.append(wrapped)

    last_err: json.JSONDecodeError | None = None
    for cand in candidates:
        try:
            return json.loads(cand)
        except json.JSONDecodeError as err:
            last_err = err
    err = last_err
    raise ValueError(
        f"JSON 解析失败：{err.msg}（第 {err.lineno} 行第 {err.colno} 列）"
    ) from None


# --------------------------------------------------------------------------- #
# 归一化
# --------------------------------------------------------------------------- #
def _pick(d: dict, field: str) -> Any:
    for k in _KEY_ALIASES[field]:
        if k in d and d[k] is not None:
            return d[k]
    return None


def _as_dict(v: Any) -> dict:
    return v if isinstance(v, dict) else {}


def _clean(v: Any) -> str:
    if v is None:
        return ""
    if not isinstance(v, str):
        v = str(v)
    return v.strip().strip(",").strip()


def _join(*parts: str) -> str:
    return ", ".join(p.strip(" ,") for p in parts if p and p.strip(" ,"))


def _parse_size(v: Any) -> tuple[int | None, int | None]:
    """接受 "1024x1536" / "1024*1536" / "1024 1536" / [1024,1536]。"""
    if v is None:
        return None, None
    if isinstance(v, (list, tuple)) and len(v) == 2:
        try:
            return int(v[0]), int(v[1])
        except (TypeError, ValueError):
            return None, None
    m = re.match(r"^\s*(\d+)\s*[xX*,;: ]\s*(\d+)\s*$", str(v))
    if m:
        return int(m.group(1)), int(m.group(2))
    return None, None


def _int_or_none(v: Any) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _build_item(inherited: dict, raw: Any, gidx: int, iidx: int, gname: str) -> dict:
    """把一条原始条目 + 继承的 defaults 合成最终输出。"""
    if isinstance(raw, str):
        item = {"positive": raw}
    elif isinstance(raw, dict):
        item = dict(raw)
    else:
        raise ValueError(f"第 {gidx + 1} 组第 {iidx + 1} 条不是字符串或对象：{raw!r}")

    pos = _pick(item, "positive")
    neg = _pick(item, "negative")
    pos = inherited.get("positive") if pos is None else pos
    neg = inherited.get("negative") if neg is None else neg

    w, h = _parse_size(item.get("size", inherited.get("size")))
    if w is None:
        w = _int_or_none(item.get("width", inherited.get("width")))
    if h is None:
        h = _int_or_none(item.get("height", inherited.get("height")))

    steps = _int_or_none(item.get("steps", inherited.get("steps")))
    seed = _int_or_none(item.get("seed", inherited.get("seed")))

    pos_suffix = item.get("positive_suffix", inherited.get("positive_suffix"))
    neg_suffix = item.get("negative_suffix", inherited.get("negative_suffix"))
    positive = _join(
        _clean(inherited.get("positive_prefix")),
        _clean(pos),
        _clean(pos_suffix),
    )
    negative = _join(
        _clean(inherited.get("negative_prefix")),
        _clean(neg),
        _clean(neg_suffix),
    )

    reserved = {
        "positive", "pos", "prompt", "正", "negative", "neg", "反",
        "steps", "width", "height", "size", "seed",
        "positive_prefix", "positive_suffix", "negative_prefix", "negative_suffix",
        "name", "comment", "note",
    }
    extra = {k: v for k, v in item.items() if k not in reserved}

    # 锚点用内容哈希（文件里插/删/挪条目后仍能重定位），位置仅作辅助
    digest = hashlib.sha1(
        (positive + "\u0000" + negative).encode("utf-8")
    ).hexdigest()[:12]

    return {
        "positive": positive,
        "negative": negative,
        "steps": steps,
        "width": w,
        "height": h,
        "seed": seed,
        "extra": extra,
        "group_index": gidx,
        "group_name": gname,
        "item_index": iidx,
        "anchor": digest,
    }


def normalize(data: Any) -> dict:
    """任意可接受的形状 -> {"defaults": {...}, "groups": [{name, defaults, items[]}]}"""
    if isinstance(data, list):
        data = {"groups": [{"name": "组1", "items": data}]}
    if not isinstance(data, dict):
        raise ValueError("顶层必须是数组或对象")

    if "groups" in data and isinstance(data["groups"], list):
        raw_groups = data["groups"]
    elif "items" in data and isinstance(data["items"], list):
        raw_groups = [{"name": data.get("name") or "组1", "items": data["items"]}]
    elif _pick(data, "positive") is not None or _pick(data, "negative") is not None:
        raw_groups = [{"name": data.get("name") or "组1", "items": [data]}]
    else:
        raise ValueError("找不到 groups / items，也不是单条 prompt")

    file_defaults = _as_dict(data.get("defaults"))
    groups: list[dict] = []
    for gi, g in enumerate(raw_groups):
        if isinstance(g, list):
            g = {"items": g}
        if not isinstance(g, dict):
            raise ValueError(f"第 {gi + 1} 个组不是对象")
        gname = str(g.get("name") or f"组{gi + 1}")
        gdefaults = dict(file_defaults)
        gdefaults.update(_as_dict(g.get("defaults")))
        items_raw = g.get("items")
        if items_raw is None:
            items_raw = [{}] if (_pick(g, "positive") is not None) else []
        if not isinstance(items_raw, list):
            items_raw = [items_raw]
        items = [
            _build_item(gdefaults, it, gi, ii, gname) for ii, it in enumerate(items_raw)
        ]
        groups.append({"name": gname, "defaults": gdefaults, "items": items})

    if not any(g["items"] for g in groups):
        raise ValueError("所有组都没有条目")
    return {"defaults": file_defaults, "groups": groups}


# --------------------------------------------------------------------------- #
# 对外接口
# --------------------------------------------------------------------------- #
def resolve_path(path: str, input_dir: str | None = None) -> str:
    """绝对路径优先；相对路径先按 ComfyUI input 目录，再按 cwd。"""
    p = (path or "").strip().strip('"').strip("'")
    if not p:
        return ""
    p = os.path.expanduser(p.replace("\\", "/") if os.name != "nt" else p)
    if os.path.isabs(p) and os.path.exists(p):
        return p
    candidates = []
    if input_dir:
        candidates.append(os.path.join(input_dir, p))
    candidates.append(os.path.abspath(p))
    for c in candidates:
        if os.path.exists(c):
            return c
    return ""


def parse_file(path: str, input_dir: str | None = None) -> dict:
    resolved = resolve_path(path, input_dir)
    if not resolved:
        raise FileNotFoundError(f"找不到文件：{path}")
    with open(resolved, "r", encoding="utf-8-sig", newline="") as fh:
        raw = fh.read()
    doc = normalize(loads_relaxed(raw))
    doc["path"] = resolved
    doc["stat"] = os.stat(resolved)
    return doc


def select_groups(groups: list[dict], spec: str | None) -> list[int]:
    """'all' / '1,3' / '-2' / '组名' 混合。"""
    spec = (spec or "").strip()
    if not spec or spec.lower() in {"all", "*", "全部"}:
        return list(range(len(groups)))
    inc: list[int] = []
    exc: list[int] = []
    for tok in [t for t in re.split(r"[,;，、\s]+", spec) if t]:
        neg = tok[0] in "-!"
        body = tok.lstrip("-!").strip()
        if not body:
            continue
        if body.isdigit():
            idx = [int(body) - 1]
        else:
            idx = [i for i, g in enumerate(groups) if g["name"] == body]
            if not idx:
                idx = [i for i, g in enumerate(groups) if body in g["name"]]
        (exc if neg else inc).extend(idx)
    chosen = inc if inc else list(range(len(groups)))
    return sorted({i for i in chosen if 0 <= i < len(groups)} - set(exc))


def flatten(doc: dict, selection: list[int]) -> list[dict]:
    out: list[dict] = []
    for gi in selection:
        out.extend(doc["groups"][gi]["items"])
    return out


def describe(doc: dict) -> list[dict]:
    return [
        {"index": i + 1, "name": g["name"], "count": len(g["items"])}
        for i, g in enumerate(doc["groups"])
    ]