"""解析器单测：容器内跑 `python3.13 tests/test_parser.py`（或本机 python3）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spb_parser import describe, flatten, loads_relaxed, normalize, select_groups  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ok = 0


def check(name, cond, extra=""):
    global ok
    if not cond:
        raise SystemExit(f"FAIL {name} {extra}")
    ok += 1


# 1) 未转义的 \( 必须原样保留
raw = r'{"items": ["a, robin \(honkai: star rail\), b"]}'
doc = normalize(loads_relaxed(raw))
check("escape", doc["groups"][0]["items"][0]["positive"] == r"a, robin \(honkai: star rail\), b",
      doc["groups"][0]["items"][0]["positive"])

# 2) 注释 + 尾逗号 + 缺外层花括号
raw2 = '''
// 注释
"groups": [
  {"name": "g1", "items": ["x, y",],},
],
'''
doc = normalize(loads_relaxed(raw2))
check("comments+trailing", len(doc["groups"]) == 1 and len(doc["groups"][0]["items"]) == 1)

# 3) 极简：只有数组，什么都不写
doc = normalize(loads_relaxed('["p1", {"positive": "p2", "steps": 20}]'))
it = doc["groups"][0]["items"]
check("minimal-list", len(it) == 2 and it[0]["steps"] is None and it[1]["steps"] == 20)
check("minimal-name", doc["groups"][0]["name"] == "组1")

# 4) defaults 继承 + prefix 拼接 + 组级覆盖
raw4 = r'''
{"defaults": {"positive_prefix": "hires", "negative": "lowres"},
 "groups": [{"name": "A", "items": ["tag1"]},
            {"name": "B", "defaults": {"negative": "bad hands"}, "items": ["tag2"]}]}
'''
doc = normalize(loads_relaxed(raw4))
a, b = doc["groups"][0]["items"][0], doc["groups"][1]["items"][0]
check("prefix", a["positive"] == "hires, tag1", a["positive"])
check("neg-file", a["negative"] == "lowres")
check("neg-group", b["negative"] == "bad hands")

# 5) size 字符串拆成 width/height
doc = normalize(loads_relaxed('{"items": [{"positive": "p", "size": "1024x1536"}]}'))
it = doc["groups"][0]["items"][0]
check("size", (it["width"], it["height"]) == (1024, 1536), (it["width"], it["height"]))

# 6) 选组
doc = normalize(loads_relaxed(
    '{"groups": [{"name": "白裙", "items": ["a", "b"]},'
    '{"name": "海滩", "items": ["c"]}, {"name": "校服", "items": ["d", "e"]}]}'))
g = doc["groups"]
check("sel-all", select_groups(g, "all") == [0, 1, 2])
check("sel-num", select_groups(g, "1,3") == [0, 2])
check("sel-exclude", select_groups(g, "-2") == [0, 2])
check("sel-name", select_groups(g, "海滩") == [1])
check("sel-partial-name", select_groups(g, "校") == [2])
check("sel-empty", select_groups(g, "") == [0, 1, 2])
check("flatten", [i["positive"] for i in flatten(g and doc, [0, 2])] == ["a", "b", "d", "e"])
check("describe", describe(doc) == [
    {"index": 1, "name": "白裙", "count": 2},
    {"index": 2, "name": "海滩", "count": 1},
    {"index": 3, "name": "校服", "count": 2},
])

# 7) 真文件（CRLF + 注释）：tests/fixtures/sample_relaxed.txt
sample = os.path.join(HERE, "fixtures", "sample_relaxed.txt")
with open(sample, "rb") as fh:
    data = fh.read()
check("crlf-fixture-is-crlf", b"\r\n" in data)
doc = normalize(loads_relaxed(data))
check("crlf-parse", len(doc["groups"]) == 2 and len(doc["groups"][0]["items"]) == 2)

# 8) 错文件报错但带行列
try:
    loads_relaxed('{"items": ["a",]} x')
except ValueError as e:
    check("error-has-loc", "第" in str(e), str(e))
else:
    raise SystemExit("FAIL 应该报错")

# 9) 锚点是内容哈希：同内容不同位置 → 同锚点；不同内容 → 不同锚点
doc = normalize(loads_relaxed('{"groups": [{"name": "g", "items": ["same", "same", "diff"]}]}'))
it = doc["groups"][0]["items"]
check("anchor-content", it[0]["anchor"] == it[1]["anchor"] != it[2]["anchor"],
      [x["anchor"] for x in it])

print(f"ALL PARSER TESTS OK ({ok} checks)")