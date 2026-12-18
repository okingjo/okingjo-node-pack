"""Parser unit tests. Run inside the container: python3.13 tests/test_parser.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nodes.spb.parser import (  # noqa: E402
    describe, flatten, loads_relaxed, normalize, normalize_lines, parse_file, select_groups,
)

HERE = os.path.dirname(os.path.abspath(__file__))
checks = 0


def check(name, condition, extra: object = ""):
    global checks
    if not condition:
        raise SystemExit(f"FAIL {name} {extra}")
    checks += 1


# 1) unescaped \( must survive verbatim
raw = r'{"items": ["a, robin \(honkai: star rail\), b"]}'
doc = normalize(loads_relaxed(raw))
check("escape", doc["groups"][0]["items"][0]["positive"] == r"a, robin \(honkai: star rail\), b",
      doc["groups"][0]["items"][0]["positive"])

# 2) comments + trailing commas + missing outer brace
raw2 = '''
// comment
"groups": [
  {"name": "g1", "items": ["x, y",],},
],
'''
doc = normalize(loads_relaxed(raw2))
check("comments+trailing+brace", len(doc["groups"]) == 1 and len(doc["groups"][0]["items"]) == 1)

# 3) minimal: bare array, nothing else
doc = normalize(loads_relaxed('["p1", {"positive": "p2", "steps": 20}]'))
items = doc["groups"][0]["items"]
check("minimal-list", len(items) == 2 and items[0]["steps"] is None and items[1]["steps"] == 20)
check("minimal-name", doc["groups"][0]["name"] == "Group 1", doc["groups"][0]["name"])

# 4) defaults inheritance, prefix join, group override
raw4 = r'''
{"defaults": {"positive_prefix": "hires", "negative": "lowres"},
 "groups": [{"name": "A", "items": ["tag1"]},
            {"name": "B", "defaults": {"negative": "bad hands"}, "items": ["tag2"]}]}
'''
doc = normalize(loads_relaxed(raw4))
first, second = doc["groups"][0]["items"][0], doc["groups"][1]["items"][0]
check("prefix", first["positive"] == "hires, tag1", first["positive"])
check("negative-from-file", first["negative"] == "lowres")
check("negative-from-group", second["negative"] == "bad hands")

# 5) size string split into width/height
doc = normalize(loads_relaxed('{"items": [{"positive": "p", "size": "1024x1536"}]}'))
item = doc["groups"][0]["items"][0]
check("size", (item["width"], item["height"]) == (1024, 1536), (item["width"], item["height"]))

# 6) group selection
doc = normalize(loads_relaxed(
    '{"groups": [{"name": "dress", "items": ["a", "b"]},'
    '{"name": "beach", "items": ["c"]}, {"name": "school", "items": ["d", "e"]}]}'))
groups = doc["groups"]
check("sel-all", select_groups(groups, "all") == [0, 1, 2])
check("sel-numbers", select_groups(groups, "1,3") == [0, 2])
check("sel-exclude", select_groups(groups, "-2") == [0, 2])
check("sel-name", select_groups(groups, "beach") == [1])
check("sel-partial-name", select_groups(groups, "sch") == [2])
check("sel-empty", select_groups(groups, "") == [0, 1, 2])
check("flatten", [i["positive"] for i in flatten(doc, [0, 2])] == ["a", "b", "d", "e"])
check("describe", describe(doc) == [
    {"index": 1, "name": "dress", "count": 2},
    {"index": 2, "name": "beach", "count": 1},
    {"index": 3, "name": "school", "count": 2},
])

# 7) real file (CRLF + comments)
sample = os.path.join(HERE, "fixtures", "sample_relaxed.txt")
with open(sample, "rb") as handle:
    blob = handle.read()
crlf_blob = blob.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
doc = normalize(loads_relaxed(blob))
doc_crlf = normalize(loads_relaxed(crlf_blob))
check("crlf-same-result",
      doc["groups"][1]["items"][0]["positive"] == doc_crlf["groups"][1]["items"][0]["positive"],
      (doc["groups"][1]["items"][0]["positive"], doc_crlf["groups"][1]["items"][0]["positive"]))
check("fixture-parse", len(doc["groups"]) == 2 and len(doc["groups"][0]["items"]) == 2)

# 8) broken input raises with a location
try:
    loads_relaxed('{"items": ["a",]} x')
except ValueError as err:
    check("error-has-location", "line" in str(err), str(err))
else:
    raise SystemExit("FAIL expected an error")

# 9) anchors are content based
doc = normalize(loads_relaxed('{"groups": [{"name": "g", "items": ["same", "same", "diff"]}]}'))
items = doc["groups"][0]["items"]
check("anchor-content", items[0]["anchor"] == items[1]["anchor"] != items[2]["anchor"],
      [i["anchor"] for i in items])

# 10) plain text batch file: one prompt per line, blank lines skipped
lines_path = os.path.join(HERE, "fixtures", "sample_lines.txt")
with open(lines_path, "rb") as handle:
    lines_blob = handle.read()
lines_crlf = lines_blob.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
check("lines-crlf-same", len(normalize_lines(lines_crlf, "sample_lines.txt")["groups"][0]["items"])
      == len(normalize_lines(lines_blob, "sample_lines.txt")["groups"][0]["items"]))
doc = parse_file(lines_path)
check("lines-one-group", len(doc["groups"]) == 1, describe(doc))
check("lines-group-name-is-file-stem", doc["groups"][0]["name"] == "sample_lines",
      doc["groups"][0]["name"])
line_items = doc["groups"][0]["items"]
check("lines-count-skips-blank", len(line_items) == 5, len(line_items))
check("lines-content-verbatim",
      line_items[1]["positive"] == r"1girl, solo, robin \(honkai: star rail\), harmony dress, cowboy shot, smiling",
      line_items[1]["positive"])
check("lines-strip-edges", line_items[2]["positive"] ==
      r"1girl, solo, robin \(honkai: star rail\), harmony dress, upper body",
      repr(line_items[2]["positive"]))
check("lines-no-params", line_items[0]["steps"] is None and line_items[0]["width"] is None)
check("lines-select-all", select_groups(doc["groups"], "all") == [0])
check("json-still-wins", normalize(loads_relaxed('["a"]'))["groups"][0]["items"][0]["positive"] == "a")

print(f"ALL PARSER TESTS OK ({checks} checks)")