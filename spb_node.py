"""Structured Prompt Batch —— 按组批量喂 prompt 的有状态加载器。

一次排队执行 = 从文件里取一条（positive/negative/steps/width/height）并推进游标。
游标与分组选择持久化到 state/<label>.json，容器重启也能续跑。
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import time

from .spb_parser import describe, flatten, parse_file, select_groups

try:  # 在 ComfyUI 进程内可用；离线单测时降级
    import folder_paths
except Exception:  # pragma: no cover
    folder_paths = None

try:
    from server import PromptServer
    from aiohttp import web
except Exception:  # pragma: no cover
    PromptServer = None
    web = None

NODE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(NODE_DIR, "state")
os.makedirs(STATE_DIR, exist_ok=True)

_CACHE: dict[str, tuple[tuple, dict]] = {}


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #
def _input_dir() -> str | None:
    try:
        return folder_paths.get_input_directory() if folder_paths else None
    except Exception:
        return None


def _state_file(label: str) -> str:
    safe = re.sub(r"[^0-9A-Za-z_.\-\u4e00-\u9fff]+", "_", (label or "default")).strip("_")
    return os.path.join(STATE_DIR, (safe or "default")[:80] + ".json")


def _load_state(label: str) -> dict:
    try:
        with open(_state_file(label), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(label: str, data: dict) -> None:
    path = _state_file(label)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except Exception:
        import traceback
        print(f"[SPB] 状态写入失败 {path}\n{traceback.format_exc()}", flush=True)


def _file_sig(path: str) -> str:
    try:
        h = hashlib.sha1()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()[:12]
    except Exception:
        return ""


def _get_doc(path: str) -> dict:
    """按 (路径, mtime, size) 缓存解析结果，避免每次执行重复解析。"""
    resolved_key = path
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    cached = _CACHE.get(resolved_key)
    if cached and key and cached[0] == key:
        return cached[1]
    doc = parse_file(path, _input_dir())
    if key:
        _CACHE[resolved_key] = (key, doc)
    return doc


def _notify(node_id, **payload) -> None:
    try:
        if PromptServer and PromptServer.instance and node_id:
            PromptServer.instance.send_sync(
                "spb_progress", {"node": str(node_id), **payload}
            )
    except Exception:
        pass


def _advance(order: str, doc: dict, selection: list[int], seed: int) -> list[dict]:
    if order == "顺序":
        return flatten(doc, selection)
    rng = random.Random(seed)
    if order == "组内打乱":
        items: list[dict] = []
        for gi in selection:
            chunk = list(doc["groups"][gi]["items"])
            rng.shuffle(chunk)
            items.extend(chunk)
        return items
    items = flatten(doc, selection)
    rng.shuffle(items)
    return items


def _empty(meta: dict) -> tuple:
    return ("", "", -1, -1, -1, json.dumps(meta, ensure_ascii=False), 0, 0, "")


def _locate(items: list[dict], prev: dict) -> int:
    """按内容锚点把游标放回文件里对应的位置。

    优先级：锚点 + 组内位置完全匹配 → 锚点匹配且位置在旧游标之后 → 首个锚点匹配 → 0。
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
# 节点
# --------------------------------------------------------------------------- #
class StructuredPromptBatch:
    CATEGORY = "prompt/batch"
    FUNCTION = "load"
    RETURN_TYPES = ("STRING", "STRING", "INT", "INT", "INT", "STRING", "INT", "INT", "STRING")
    RETURN_NAMES = (
        "positive", "negative", "steps", "width", "height",
        "meta", "index", "total", "group_name",
    )
    DESCRIPTION = (
        "读取结构化 JSON（后缀随意）并按组逐条输出 prompt。"
        "读取按钮列出文件里的组，勾选后按队列次数逐条推进，游标自动落盘可续跑。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "file_path": ("STRING", {"default": "", "multiline": False,
                                         "tooltip": "JSON/TXT 的绝对路径，或 input 目录下的相对路径"}),
                "groups": ("STRING", {"default": "all", "multiline": False,
                                      "tooltip": "all / 1,3 / -2 / 组名，点『读取』后可勾选"}),
            },
            "optional": {
                "label": ("STRING", {"default": "", "multiline": False,
                                     "tooltip": "状态槽位名，留空=用文件名；不同槽位各自记游标"}),
                "resume": (["续跑", "从头"], {"default": "续跑"}),
                "order": (["顺序", "组内打乱", "全局打乱"], {"default": "顺序"}),
                "on_end": (["停止", "循环", "停在最后一条"], {"default": "停止"}),
                "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF, "step": 1}),
            },
            "hidden": {"unique_id": "UNIQUE_ID"},
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # 有状态节点必须每次都重算，否则 ComfyUI 会命中缓存、游标不动
        return float("NaN")

    # ------------------------------------------------------------------ #
    def load(self, file_path, groups, label="", resume="续跑", order="顺序",
             on_end="停止", seed=0, unique_id=None):
        if not (file_path or "").strip():
            _notify(unique_id, error="未填写文件路径")
            return _empty({"error": "未填写文件路径"})

        try:
            doc = _get_doc(file_path.strip())
        except Exception as err:
            msg = str(err)
            _notify(unique_id, error=msg)
            return _empty({"error": msg})

        selection = select_groups(doc["groups"], groups)
        if not selection:
            msg = "勾选的组里没有条目"
            _notify(unique_id, error=msg)
            return _empty({"error": msg, "groups": describe(doc)})

        items = _advance(order, doc, selection, int(seed))
        total = len(items)
        sel_names = [doc["groups"][gi]["name"] for gi in selection]
        slot = (label or "").strip() or os.path.basename(doc["path"])

        prev = _load_state(slot) if resume == "续跑" else {}
        same_target = prev.get("path") == doc["path"] and prev.get("sel") == sel_names
        cursor = _locate(items, prev) if same_target else 0
        cursor = max(0, min(cursor, total))

        # 命中末尾
        if cursor >= total:
            if on_end == "循环":
                cursor = 0
            elif on_end == "停在最后一条":
                cursor = total - 1
            else:
                state = {
                    "path": doc["path"], "sel": sel_names, "total": total,
                    "cursor": total, "last_anchor": prev.get("last_anchor"),
                    "last_pos": prev.get("last_pos"), "last_group": prev.get("last_group"),
                    "sig": _file_sig(doc["path"]), "updated": time.time(), "done": True,
                }
                _save_state(slot, state)
                meta = {"done": True, "total": total, "slot": slot,
                        "file": doc["path"], "groups": describe(doc)}
                _notify(unique_id, done=True, index=total, total=total,
                        group="", gi=0, gt=len(selection))
                return _empty(meta)

        item = items[cursor]
        if on_end == "循环":
            nxt = (cursor + 1) % total
        elif on_end == "停在最后一条":
            nxt = min(cursor + 1, total - 1)
        else:
            nxt = cursor + 1

        gcount = len(doc["groups"][item["group_index"]]["items"])
        meta = {
            "file": doc["path"],
            "slot": slot,
            "group": item["group_name"],
            "group_index": item["group_index"] + 1,
            "item_index": item["item_index"] + 1,
            "group_total": gcount,
            "index": cursor + 1,
            "total": total,
            "groups": describe(doc),
            "extra": item["extra"],
        }
        state = {
            "path": doc["path"], "sel": sel_names, "total": total,
            "cursor": nxt, "last_anchor": item["anchor"],
            "last_pos": item["item_index"], "last_group": item["group_name"],
            "sig": _file_sig(doc["path"]), "updated": time.time(),
            "done": nxt >= total and on_end != "循环",
        }
        _save_state(slot, state)
        _notify(unique_id, index=cursor + 1, total=total, group=item["group_name"],
                gi=item["item_index"] + 1, gt=gcount, done=False, slot=slot)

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


NODE_CLASS_MAPPINGS = {"StructuredPromptBatch": StructuredPromptBatch}
NODE_DISPLAY_NAME_MAPPINGS = {"StructuredPromptBatch": "Structured Prompt Batch (按组批量)"}


# --------------------------------------------------------------------------- #
# HTTP 路由：给前端 UI 用
# --------------------------------------------------------------------------- #
if PromptServer is not None and getattr(PromptServer, "instance", None) is not None:
    routes = PromptServer.instance.routes

    def _json(payload, status=200):
        return web.json_response(payload, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))

    @routes.get("/spb/read")
    async def spb_read(request):
        path = request.query.get("path", "")
        try:
            doc = _get_doc(path.strip())
        except Exception as err:
            return _json({"ok": False, "error": str(err)}, 400)
        return _json({
            "ok": True,
            "path": doc["path"],
            "groups": describe(doc),
            "total": sum(len(g["items"]) for g in doc["groups"]),
        })

    @routes.get("/spb/state")
    async def spb_state(request):
        label = request.query.get("label", "")
        st = _load_state(label or "default")
        return _json({"ok": True, "state": st, "label": label, "slot_file": _state_file(label or "default")})

    @routes.get("/spb/debug")
    async def spb_debug(request):
        try:
            files = sorted(os.listdir(STATE_DIR))
        except Exception as err:
            files = [f"<{err}>"]
        return _json({"node_dir": NODE_DIR, "state_dir": STATE_DIR, "files": files})

    @routes.get("/spb/reset")
    async def spb_reset(request):
        label = request.query.get("label", "") or "default"
        st = _load_state(label)
        st.update({"cursor": 0, "last_anchor": None, "done": False, "updated": time.time()})
        _save_state(label, st)
        return _json({"ok": True, "state": st})

    @routes.get("/spb/back")
    async def spb_back(request):
        label = request.query.get("label", "") or "default"
        st = _load_state(label)
        st.update({"cursor": max(0, int(st.get("cursor") or 0) - 1),
                   "last_anchor": None, "done": False, "updated": time.time()})
        _save_state(label, st)
        return _json({"ok": True, "state": st})

    @routes.get("/spb/files")
    async def spb_files(request):
        root = request.query.get("dir") or _input_dir() or ""
        out = []
        try:
            for name in sorted(os.listdir(root)):
                low = name.lower()
                if not low.endswith((".json", ".txt", ".yaml", ".yml")):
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