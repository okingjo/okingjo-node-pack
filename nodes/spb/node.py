"""Structured Prompt Batch — a stateful prompt loader.

One queued run = one item from the file (positive / negative / steps / width / height).
The cursor and the selected groups are persisted to ``state/spb/<slot>.json`` so a batch
survives a ComfyUI restart. All user-facing strings are English.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import time
from collections import OrderedDict

from .parser import describe, flatten, parse_bytes, resolve_path, select_groups

try:  # available inside ComfyUI; absent when running the tests standalone
    import folder_paths
except Exception:  # pragma: no cover
    folder_paths = None

try:
    from server import PromptServer
    from aiohttp import web
except Exception:  # pragma: no cover
    PromptServer = None
    web = None

# nodes/spb/node.py -> nodes/spb -> nodes -> <pack root>
PACK_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATE_DIR = os.path.join(PACK_DIR, "state", "spb")
os.makedirs(STATE_DIR, exist_ok=True)

_DOCS: "OrderedDict[str, dict]" = OrderedDict()
_MAX_DOCS = 64


def _cache_doc(doc: dict) -> dict:
    key = doc["hash"]
    _DOCS[key] = doc
    _DOCS.move_to_end(key)
    while len(_DOCS) > _MAX_DOCS:
        _DOCS.popitem(last=False)
    return doc


def _read_bytes(path: str) -> tuple[str, bytes]:
    resolved = resolve_path(path, _input_dir())
    if not resolved:
        raise FileNotFoundError(f"file not found: {path}")
    with open(resolved, "rb") as fh:
        return resolved, fh.read()


def _current_doc(path: str) -> dict:
    """Always read the file (small) and cache the parsed result by content hash."""
    resolved, blob = _read_bytes(path)
    digest = hashlib.sha1(blob).hexdigest()[:12]
    doc = _DOCS.get(digest)
    if doc is None:
        doc = parse_bytes(blob, resolved)
        doc["path"] = resolved
        doc["hash"] = digest
        _cache_doc(doc)
    doc["path"] = resolved
    return doc


def _file_hash(path: str) -> str:
    try:
        _, blob = _read_bytes(path)
        return hashlib.sha1(blob).hexdigest()[:12]
    except Exception:
        return ""
def _input_dir() -> str | None:
    try:
        return folder_paths.get_input_directory() if folder_paths else None
    except Exception:
        return None


def _state_file(slot: str) -> str:
    safe = re.sub(r"[^0-9A-Za-z_.\-\u4e00-\u9fff]+", "_", (slot or "default")).strip("_")
    return os.path.join(STATE_DIR, (safe or "default")[:80] + ".json")


def _load_state(slot: str) -> dict:
    try:
        with open(_state_file(slot), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(slot: str, data: dict) -> None:
    path = _state_file(slot)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except Exception:
        import traceback
        print(f"[OKP] cannot write state file {path}\n{traceback.format_exc()}", flush=True)


def _notify(node_id, **payload) -> None:
    try:
        if PromptServer and PromptServer.instance and node_id:
            PromptServer.instance.send_sync("okp_spb_progress", {"node": str(node_id), **payload})
    except Exception:
        pass


def _order_items(order: str, doc: dict, selection: list[int], seed: int) -> list[dict]:
    if order == "sequential":
        return flatten(doc, selection)
    rng = random.Random(seed)
    if order == "shuffle inside groups":
        out: list[dict] = []
        for gi in selection:
            chunk = list(doc["groups"][gi]["items"])
            rng.shuffle(chunk)
            out.extend(chunk)
        return out
    items = flatten(doc, selection)
    rng.shuffle(items)
    return items


def _empty(meta: dict) -> tuple:
    return ("", "", -1, -1, -1, json.dumps(meta, ensure_ascii=False), 0, 0, "")


def _locate(items: list[dict], prev: dict) -> int:
    """Put the cursor back where it was, using the content anchor.

    Order: anchor + group/item position -> anchor at/after the old cursor -> first anchor -> 0.
    """
    anchor = prev.get("last_anchor")
    if not anchor:
        return int(prev.get("cursor") or 0)
    hits = [i for i, it in enumerate(items) if it["anchor"] == anchor]
    if not hits:
        return 0
    pos = prev.get("last_pos")
    grp = prev.get("last_group")
    if pos is not None:
        for i in hits:
            if items[i]["item_index"] == pos and items[i]["group_name"] == grp:
                return i + 1
    cursor = int(prev.get("cursor") or 0)
    forward = [i for i in hits if i + 1 >= cursor]
    return (forward or hits)[0] + 1


# --------------------------------------------------------------------------- #
# node
# --------------------------------------------------------------------------- #
class OKP_StructuredPromptBatch:
    CATEGORY = "OKP/prompt"
    FUNCTION = "load"
    RETURN_TYPES = ("STRING", "STRING", "INT", "INT", "INT", "STRING", "INT", "INT", "STRING")
    RETURN_NAMES = (
        "positive", "negative", "steps", "width", "height",
        "meta", "index", "total", "group_name",
    )
    DESCRIPTION = (
        "Reads a structured JSON prompt file (any extension) and outputs one item per queued run. "
        "Click 'Read' to list the groups, tick the ones you want, then queue as many runs as you need. "
        "The cursor is saved, so a batch can be resumed after a restart."
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "file_path": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "Absolute path, or a path relative to the ComfyUI input directory.",
                }),
                "groups": ("STRING", {
                    "default": "all",
                    "multiline": False,
                    "tooltip": "all | 1,3 | -2 | group name. Ticking groups in the panel writes this value.",
                }),
            },
            "optional": {
                "label": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "State slot name. Empty = file name. Each slot keeps its own cursor.",
                }),
                "start_from": (["beginning", "continue", "custom"], {
                    "default": "continue",
                    "tooltip": "beginning = first pass starts at item 1; continue = resume the saved cursor; "
                               "custom = first pass starts at start_index.",
                }),
                "start_index": ("INT", {
                    "default": 1, "min": 1, "max": 1000000, "step": 1,
                    "tooltip": "Used when start_from = custom (1-based item index across the selected groups).",
                }),
                "order": (["sequential", "shuffle inside groups", "shuffle all"], {
                    "default": "sequential",
                }),
                "on_end": (["stop", "loop", "stay on last"], {"default": "stop"}),
                "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF, "step": 1}),
                "snapshot": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "Content hash written by the panel. Binds a queued run to the file content it was "
                               "read from, so editing the file or loading another one mid-queue cannot mix batches.",
                }),
            },
            "hidden": {"unique_id": "UNIQUE_ID"},
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # A stateful loader must run every time, otherwise ComfyUI caches the first output.
        return float("NaN")

    # ------------------------------------------------------------------ #
    def load(self, file_path, groups, label="", start_from="continue", start_index=1,
             order="sequential", on_end="stop", seed=0, snapshot="", unique_id=None):
        if not (file_path or "").strip():
            _notify(unique_id, error="file_path is empty")
            return _empty({"error": "file_path is empty"})

        try:
            doc = _current_doc(file_path.strip())
        except Exception as err:
            message = str(err)
            _notify(unique_id, error=message)
            return _empty({"error": message})

        # A queued prompt carries the hash of the content it was read from. If the file has changed
        # since then, keep the old content (that is what the user queued) when it is still cached.
        warning = ""
        wanted = (snapshot or "").strip()
        if wanted and wanted != doc["hash"]:
            cached = _DOCS.get(wanted)
            if cached is not None:
                doc = cached
                warning = "used the content this prompt was queued with (the file has changed since)"
            else:
                warning = "the queued content is no longer available; used the current file"

        selection = select_groups(doc["groups"], groups)
        if not selection:
            message = "the selected groups contain no items"
            _notify(unique_id, error=message)
            return _empty({"error": message, "groups": describe(doc)})

        items = _order_items(order, doc, selection, int(seed))
        total = len(items)
        selected_names = [doc["groups"][gi]["name"] for gi in selection]
        slot = (label or "").strip() or os.path.basename(doc["path"])

        prev = _load_state(slot)
        same_target = (
            prev.get("path") == doc["path"]
            and prev.get("sel") == selected_names
            and prev.get("sig") == doc["hash"]
        )
        cursor = _locate(items, prev) if same_target else 0

        # "beginning" / "custom" seek once per (mode, index) change, then keep advancing;
        # "continue" never seeks.
        seek_key = f"{start_from}:{start_index if start_from == 'custom' else 1}"
        if start_from != "continue" and prev.get("seek_key") != seek_key:
            cursor = 0 if start_from == "beginning" else max(0, int(start_index) - 1)
        cursor = max(0, min(cursor, total))

        if cursor >= total:
            if on_end == "loop":
                cursor = 0
            elif on_end == "stay on last":
                cursor = total - 1
            else:
                _save_state(slot, {
                    "path": doc["path"], "sel": selected_names, "total": total,
                    "cursor": total, "last_anchor": prev.get("last_anchor"),
                    "last_pos": prev.get("last_pos"), "last_group": prev.get("last_group"),
                    "seek_key": seek_key, "sig": doc["hash"],
                    "updated": time.time(), "done": True,
                })
                meta = {"done": True, "total": total, "slot": slot, "hash": doc["hash"],
                        "file": doc["path"], "groups": describe(doc)}
                if warning:
                    meta["warning"] = warning
                _notify(unique_id, done=True, index=total, total=total,
                        group="", gi=0, gt=len(selection))
                return _empty(meta)

        item = items[cursor]
        if on_end == "loop":
            nxt = (cursor + 1) % total
        elif on_end == "stay on last":
            nxt = min(cursor + 1, total - 1)
        else:
            nxt = cursor + 1

        group_total = len(doc["groups"][item["group_index"]]["items"])
        meta = {
            "file": doc["path"],
            "slot": slot,
            "group": item["group_name"],
            "group_index": item["group_index"] + 1,
            "item_index": item["item_index"] + 1,
            "group_total": group_total,
            "index": cursor + 1,
            "total": total,
            "start_from": start_from,
            "hash": doc["hash"],
            "groups": describe(doc),
            "extra": item["extra"],
        }
        if warning:
            meta["warning"] = warning
        _save_state(slot, {
            "path": doc["path"], "sel": selected_names, "total": total,
            "cursor": nxt, "last_anchor": item["anchor"],
            "last_pos": item["item_index"], "last_group": item["group_name"],
            "seek_key": seek_key, "sig": doc["hash"], "updated": time.time(),
            "done": nxt >= total and on_end != "loop",
        })
        _notify(unique_id, index=cursor + 1, total=total, group=item["group_name"],
                gi=item["item_index"] + 1, gt=group_total, done=False, slot=slot)

        return (
            item["positive"],
            item["negative"],
            -1 if item["steps"] is None else int(item["steps"]),
            -1 if item["width"] is None else int(item["width"]),
            -1 if item["height"] is None else int(item["height"]),
            json.dumps(meta, ensure_ascii=False),
            cursor + 1,
            total,
            item["group_name"],
        )


NODE_CLASS_MAPPINGS = {"OKP_StructuredPromptBatch": OKP_StructuredPromptBatch}
NODE_DISPLAY_NAME_MAPPINGS = {"OKP_StructuredPromptBatch": "Structured Prompt Batch (OKP)"}


# --------------------------------------------------------------------------- #
# HTTP routes used by the front-end panel
# --------------------------------------------------------------------------- #
if PromptServer is not None and getattr(PromptServer, "instance", None) is not None:
    routes = PromptServer.instance.routes

    def _json(payload, status: int = 200):
        return web.json_response(
            payload, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False)
        )

    @routes.get("/okp/spb/read")
    async def okp_spb_read(request):
        path = request.query.get("path", "")
        try:
            doc = _current_doc(path.strip())
        except Exception as err:
            return _json({"ok": False, "error": str(err)}, 400)
        return _json({
            "ok": True,
            "path": doc["path"],
            "hash": doc["hash"],
            "groups": describe(doc),
            "total": sum(len(g["items"]) for g in doc["groups"]),
        })

    @routes.get("/okp/spb/hash")
    async def okp_spb_hash(request):
        path = request.query.get("path", "")
        return _json({"ok": bool(_file_hash(path.strip())), "hash": _file_hash(path.strip())})

    @routes.get("/okp/spb/state")
    async def okp_spb_state(request):
        slot = request.query.get("label", "")
        return _json({
            "ok": True,
            "state": _load_state(slot or "default"),
            "label": slot,
            "slot_file": _state_file(slot or "default"),
        })

    @routes.get("/okp/spb/reset")
    async def okp_spb_reset(request):
        slot = request.query.get("label", "") or "default"
        st = _load_state(slot)
        st.update({"cursor": 0, "last_anchor": None, "seek_key": None,
                   "done": False, "updated": time.time()})
        _save_state(slot, st)
        return _json({"ok": True, "state": st})

    @routes.get("/okp/spb/back")
    async def okp_spb_back(request):
        slot = request.query.get("label", "") or "default"
        st = _load_state(slot)
        st.update({"cursor": max(0, int(st.get("cursor") or 0) - 1),
                   "last_anchor": None, "done": False, "updated": time.time()})
        _save_state(slot, st)
        return _json({"ok": True, "state": st})

    @routes.get("/okp/spb/files")
    async def okp_spb_files(request):
        root = request.query.get("dir") or _input_dir() or ""
        out = []
        try:
            for name in sorted(os.listdir(root)):
                if not name.lower().endswith((".json", ".txt", ".yaml", ".yml")):
                    continue
                full = os.path.join(root, name)
                if not os.path.isfile(full):
                    continue
                try:
                    size = os.path.getsize(full)
                except OSError:
                    size = 0
                out.append({"name": name, "size": size})
        except Exception as err:
            return _json({"ok": False, "error": str(err), "dir": root}, 400)
        return _json({"ok": True, "dir": root, "files": out})

    @routes.get("/okp/spb/debug")
    async def okp_spb_debug(request):
        try:
            files = sorted(os.listdir(STATE_DIR))
        except Exception as err:
            files = [f"<{err}>"]
        return _json({"pack_dir": PACK_DIR, "state_dir": STATE_DIR, "files": files})