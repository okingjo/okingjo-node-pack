#!/usr/bin/env python3
"""校验并预览批量 prompt 文件（不依赖 ComfyUI）。

用法:
    python3 tools/validate.py FILE [--groups 1,3] [--limit 20] [--json]

退出码: 0 = 可解析（可能有 warning）, 1 = 解析失败
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spb_parser import describe, flatten, parse_file, select_groups  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="校验 structured-prompt-batch 的批量 prompt 文件")
    ap.add_argument("file", help="文件路径（后缀随意，内容按 JSON 解析）")
    ap.add_argument("--groups", default="all", help="只校验被选中的组：all / 1,3 / -2 / 组名")
    ap.add_argument("--limit", type=int, default=0, help="每条组只打印前 N 条（0 = 全部）")
    ap.add_argument("--json", action="store_true", help="输出机器可读的 JSON 摘要")
    args = ap.parse_args()

    try:
        doc = parse_file(args.file)
    except Exception as err:  # noqa: BLE001
        if args.json:
            print(json.dumps({"ok": False, "error": str(err)}, ensure_ascii=False))
        else:
            print(f"✗ 解析失败: {err}")
        return 1

    groups = doc["groups"]
    sel = select_groups(groups, args.groups)
    items = flatten(doc, sel)

    warnings: list[str] = []
    seen_names: dict[str, int] = {}
    for g in groups:
        seen_names[g["name"]] = seen_names.get(g["name"], 0) + 1
    for name, n in seen_names.items():
        if n > 1:
            warnings.append(f"组名重复 {n} 次：{name}")
    for g in groups:
        seen: dict[str, int] = {}
        for it in g["items"]:
            if not it["positive"].strip():
                warnings.append(f"[{g['name']}] 有一张图没有 positive")
            key = it["positive"] + "\x00" + it["negative"]
            seen[key] = seen.get(key, 0) + 1
        for key, n in seen.items():
            if n > 1:
                warnings.append(f"[{g['name']}] 有 {n} 条完全相同的 prompt（会重复出图）")
            del key
    for it in items:
        w, h = it["width"], it["height"]
        if (w is None) != (h is None):
            warnings.append(
                f"[{it['group_name']}] 第 {it['item_index'] + 1} 条只写了 width/height 之一"
            )

    if args.json:
        print(json.dumps({
            "ok": True,
            "file": doc["path"],
            "groups": describe(doc),
            "selected": [groups[i]["name"] for i in sel],
            "selected_count": len(items),
            "items": [
                {
                    "index": i + 1,
                    "group": it["group_name"],
                    "item": it["item_index"] + 1,
                    "positive": it["positive"],
                    "negative": it["negative"],
                    "steps": it["steps"],
                    "width": it["width"],
                    "height": it["height"],
                    "extra": it["extra"],
                }
                for i, it in enumerate(items)
            ],
            "warnings": warnings,
        }, ensure_ascii=False, indent=1))
        return 0

    print(f"文件: {doc['path']}")
    print(f"组: {len(groups)}  总条数: {sum(len(g['items']) for g in groups)}")
    for i, g in enumerate(groups):
        mark = "✓" if i in sel else " "
        print(f"  [{mark}] {i + 1}. {g['name']}  ({len(g['items'])} 张)")
    print(f"本次选中: {len(items)} 张  ({', '.join(groups[i]['name'] for i in sel) or '无'})")

    print("\n条目:")
    shown = 0
    for i, it in enumerate(items):
        if args.limit and shown >= args.limit:
            print(f"  … 其余 {len(items) - shown} 条省略")
            break
        shown += 1
        bits = [f"#{i + 1}", f"[{it['group_name']} {it['item_index'] + 1}/{len(groups[it['group_index']]['items'])}]"]
        if it["steps"] is not None:
            bits.append(f"steps={it['steps']}")
        if it["width"] and it["height"]:
            bits.append(f"{it['width']}x{it['height']}")
        if it["extra"]:
            bits.append("extra=" + ",".join(it["extra"]))
        pos = it["positive"].replace("\n", " ⏎ ")
        print(f"  {' '.join(bits)}  {pos[:96]}{'…' if len(pos) > 96 else ''}")
        if it["negative"]:
            neg = it["negative"].replace("\n", " ⏎ ")
            print(f"       neg: {neg[:80]}{'…' if len(neg) > 80 else ''}")

    if warnings:
        print("\n警告:")
        for w in warnings:
            print(f"  ! {w}")
    else:
        print("\n✓ 没有发现问题")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())