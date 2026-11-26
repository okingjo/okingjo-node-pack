#!/usr/bin/env python3
"""Validate and preview a batch prompt file (no ComfyUI required).

Usage:
    python3 tools/validate.py FILE [--groups all|1,3|-2|name] [--limit N] [--json]

Exit code: 0 = parsed (warnings possible), 1 = parse failure.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nodes.spb.parser import describe, flatten, parse_file, select_groups  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a structured-prompt-batch file")
    parser.add_argument("file", help="path to the file (any extension, parsed as JSON)")
    parser.add_argument("--groups", default="all", help="only check these: all | 1,3 | -2 | name")
    parser.add_argument("--limit", type=int, default=0, help="print at most N items (0 = all)")
    parser.add_argument("--json", action="store_true", help="machine readable summary")
    args = parser.parse_args()

    try:
        doc = parse_file(args.file)
    except Exception as err:  # noqa: BLE001
        if args.json:
            print(json.dumps({"ok": False, "error": str(err)}, ensure_ascii=False))
        else:
            print(f"FAIL: {err}")
        return 1

    groups = doc["groups"]
    selection = select_groups(groups, args.groups)
    items = flatten(doc, selection)

    warnings: list[str] = []
    name_counts: dict[str, int] = {}
    for group in groups:
        name_counts[group["name"]] = name_counts.get(group["name"], 0) + 1
    for name, count in name_counts.items():
        if count > 1:
            warnings.append(f"duplicate group name used {count} times: {name}")
    for group in groups:
        seen: dict[str, int] = {}
        for item in group["items"]:
            if not item["positive"].strip():
                warnings.append(f"[{group['name']}] an item has an empty positive prompt")
            key = item["positive"] + "\x00" + item["negative"]
            seen[key] = seen.get(key, 0) + 1
        for count in seen.values():
            if count > 1:
                warnings.append(f"[{group['name']}] {count} identical prompts (they will render the same image)")
    for item in items:
        if (item["width"] is None) != (item["height"] is None):
            warnings.append(
                f"[{item['group_name']}] item {item['item_index'] + 1} has only one of width/height"
            )

    if args.json:
        print(json.dumps({
            "ok": True,
            "file": doc["path"],
            "groups": describe(doc),
            "selected": [groups[i]["name"] for i in selection],
            "selected_count": len(items),
            "items": [
                {
                    "index": i + 1,
                    "group": item["group_name"],
                    "item": item["item_index"] + 1,
                    "positive": item["positive"],
                    "negative": item["negative"],
                    "steps": item["steps"],
                    "width": item["width"],
                    "height": item["height"],
                    "extra": item["extra"],
                }
                for i, item in enumerate(items)
            ],
            "warnings": warnings,
        }, ensure_ascii=False, indent=1))
        return 0

    print(f"file: {doc['path']}")
    print(f"groups: {len(groups)}   items: {sum(len(g['items']) for g in groups)}")
    for i, group in enumerate(groups):
        mark = "x" if i in selection else " "
        print(f"  [{mark}] {i + 1}. {group['name']}  ({len(group['items'])} items)")
    print(f"selected: {len(items)} items  ({', '.join(groups[i]['name'] for i in selection) or 'none'})")

    print("\nitems:")
    shown = 0
    for i, item in enumerate(items):
        if args.limit and shown >= args.limit:
            print(f"  ... {len(items) - shown} more")
            break
        shown += 1
        bits = [
            f"#{i + 1}",
            f"[{item['group_name']} {item['item_index'] + 1}/{len(groups[item['group_index']]['items'])}]",
        ]
        if item["steps"] is not None:
            bits.append(f"steps={item['steps']}")
        if item["width"] and item["height"]:
            bits.append(f"{item['width']}x{item['height']}")
        if item["extra"]:
            bits.append("extra=" + ",".join(item["extra"]))
        positive = item["positive"].replace("\n", " / ")
        print(f"  {' '.join(bits)}  {positive[:96]}{'...' if len(positive) > 96 else ''}")
        if item["negative"]:
            negative = item["negative"].replace("\n", " / ")
            print(f"       neg: {negative[:80]}{'...' if len(negative) > 80 else ''}")

    if warnings:
        print("\nwarnings:")
        for warning in warnings:
            print(f"  ! {warning}")
        return 0
    print("\nOK, no problems found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())