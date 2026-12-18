"""End-to-end behaviour tests: really queue prompts and read /history.

Run from the host:  python3 tests/test_server.py
"""
import glob
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import uuid

BASE = "http://127.0.0.1:8188"
NODE = "OKP_StructuredPromptBatch"
STATE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "spb"
)

fails = []
checks = 0


def check(name, condition, extra: object = ""):
    global checks
    checks += 1
    if condition:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {extra}")
        fails.append(name)


def post(path, payload):
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    return json.load(urllib.request.urlopen(request))


def get(path):
    with urllib.request.urlopen(BASE + path) as response:
        return json.load(response)


def queue(inputs):
    graph = {
        "1": {"class_type": NODE, "inputs": inputs},
        "2": {"class_type": "PreviewAny", "inputs": {"source": ["1", 5]}},
        "3": {"class_type": "PreviewAny", "inputs": {"source": ["1", 0]}},
        "4": {"class_type": "PreviewAny", "inputs": {"source": ["1", 2]}},
        "5": {"class_type": "PreviewAny", "inputs": {"source": ["1", 3]}},
        "6": {"class_type": "PreviewAny", "inputs": {"source": ["1", 4]}},
    }
    prompt_id = post("/prompt", {"prompt": graph, "client_id": f"okp-{uuid.uuid4()}"})["prompt_id"]
    for _ in range(150):
        history = get(f"/history/{prompt_id}")
        if prompt_id not in history:
            time.sleep(0.3)
            continue
        entry = history[prompt_id]
        if entry.get("status", {}).get("status_str") == "error":
            raise SystemExit(f"execution error: {json.dumps(entry['status'], ensure_ascii=False)[:400]}")
        outputs = entry.get("outputs", {})
        return {
            "meta": json.loads(outputs.get("2", {}).get("text", ["{}"])[0]),
            "positive": outputs.get("3", {}).get("text", [""])[0],
            "steps": outputs.get("4", {}).get("text", [""])[0],
            "width": outputs.get("5", {}).get("text", [""])[0],
            "height": outputs.get("6", {}).get("text", [""])[0],
        }
    raise SystemExit("history timeout")


def inputs(**overrides):
    values = {
        "file_path": "spb_test.txt",
        "groups": "all",
        "label": overrides.pop("label", "ci"),
        "start_from": "continue",
        "start_index": 1,
        "order": "sequential",
        "on_end": "stop",
        "seed": 0,
    }
    values.update(overrides)
    return values


def reset_state():
    for path in glob.glob(os.path.join(STATE_DIR, "ci*.json")):
        os.remove(path)


def read_state(slot):
    return get(f"/okp/spb/state?label={urllib.parse.quote(slot)}")["state"]


print("== 1. sequential + stop (4 items, 5 runs) ==")
reset_state()
sequence = []
for i in range(5):
    result = queue(inputs(label="ci_seq", start_from="beginning" if i == 0 else "continue"))
    sequence.append((result["meta"].get("index"), result["meta"].get("group"),
                     result["positive"], result["meta"].get("done")))
check("item 1", sequence[0][0] == 1 and sequence[0][1] == "白裙舞台", sequence[0][:2])
check("item 2 content", sequence[1][0] == 2 and "cowboy shot" in sequence[1][2], sequence[1][2][:60])
check("crosses into group 2", sequence[2][0] == 3 and sequence[2][1] == "夏日海滩", sequence[2][:2])
check("item 4", sequence[3][0] == 4, sequence[3][:2])
check("exhausted -> empty + done", sequence[4][3] is True and sequence[4][2] == "", sequence[4][:2])

print("== 2. group filter ==")
reset_state()
result = queue(inputs(label="ci_g2", groups="2", start_from="beginning"))
check("only group 2", result["meta"]["group"] == "夏日海滩" and result["meta"]["total"] == 2, result["meta"])
check("missing size -> -1", str(result["width"]) == "-1" and str(result["height"]) == "-1",
      (result["width"], result["height"]))

print("== 3. per-item steps / size ==")
reset_state()
queue(inputs(label="ci_meta", start_from="beginning"))
result = queue(inputs(label="ci_meta"))
check("steps=30", str(result["steps"]) == "30", result["steps"])
check("size 1024x1536", (str(result["width"]), str(result["height"])) == ("1024", "1536"),
      (result["width"], result["height"]))
check("group index", result["meta"]["item_index"] == 2 and result["meta"]["group_total"] == 2, result["meta"])

print("== 4. loop ==")
reset_state()
looped = []
for i in range(3):
    result = queue(inputs(label="ci_loop", groups="2", on_end="loop",
                          start_from="beginning" if i == 0 else "continue"))
    looped.append(result["meta"]["index"])
check("loop 1,2,1", looped == [1, 2, 1], looped)

print("== 5. stay on last ==")
reset_state()
stayed = []
for i in range(3):
    result = queue(inputs(label="ci_stay", groups="2", on_end="stay on last",
                          start_from="beginning" if i == 0 else "continue"))
    stayed.append(result["meta"]["index"])
check("stay 1,2,2", stayed == [1, 2, 2], stayed)

print("== 6. shuffle (same seed = same order) ==")
def shuffled(label):
    reset_state()
    out = []
    for i in range(4):
        result = queue(inputs(label=label, order="shuffle inside groups", seed=7,
                              start_from="beginning" if i == 0 else "continue"))
        out.append(result["positive"])
    return out

first_run = shuffled("ci_shuf")
second_run = shuffled("ci_shuf2")
check("same seed -> same order", first_run == second_run, (first_run, second_run))
check("all four items used", len(set(first_run)) == 4, first_run)

print("== 7. start_from = custom (start at item 3) ==")
reset_state()
custom = []
for i in range(2):
    result = queue(inputs(label="ci_custom", start_from="custom", start_index=3))
    custom.append(result["meta"]["index"])
check("custom seeks to 3 then advances", custom == [3, 4], custom)
result = queue(inputs(label="ci_custom", start_from="beginning"))
check("switching to beginning re-seeks", result["meta"]["index"] == 1, result["meta"]["index"])

print("== 8. minimal file (bare array) ==")
reset_state()
result = queue(inputs(label="ci_min", file_path="spb_minimal.txt", start_from="beginning"))
check("string item works", result["positive"] == "1girl, solo, minimal fixture one", result["positive"])
check("steps -> -1", str(result["steps"]) == "-1", result["steps"])
result = queue(inputs(label="ci_min", file_path="spb_minimal.txt"))
check("second item steps=20", str(result["steps"]) == "20", result["steps"])

print("== 9. bad path does not break the queue ==")
reset_state()
result = queue(inputs(label="ci_err", file_path="no_such_file.json", start_from="beginning"))
check("empty output + error", result["positive"] == "" and "error" in result["meta"], result["meta"])

print("== 10. routes: read / state / reset ==")
reset_state()
queue(inputs(label="ci_state", file_path="spb_minimal.txt", start_from="beginning"))
queue(inputs(label="ci_state", file_path="spb_minimal.txt"))
doc = get(f"/okp/spb/read?path={urllib.parse.quote('spb_test.txt')}")
check("read: 2 groups, 4 items", len(doc["groups"]) == 2 and doc["total"] == 4, doc)
state = read_state("ci_state")
check("state cursor=2", state.get("cursor") == 2 and state.get("path", "").endswith("spb_minimal.txt"),
      (state.get("cursor"), state.get("path")))
after_reset = get(f"/okp/spb/reset?label=ci_state")["state"]
check("reset -> 0", after_reset.get("cursor") == 0, after_reset)

print("== 11. plain text batch file (one prompt per line, blank lines skipped) ==")
reset_state()
doc = get(f"/okp/spb/read?path={urllib.parse.quote('spb_lines.txt')}")
check("one group named after the file",
      len(doc["groups"]) == 1 and doc["groups"][0]["count"] == 3, doc)
lines_out = []
for i in range(3):
    result = queue(inputs(label="ci_lines", file_path="spb_lines.txt",
                          start_from="beginning" if i == 0 else "continue"))
    lines_out.append(result["positive"])
check("three lines in order", lines_out == [
    "1girl, solo, plain text line one",
    r"1girl, solo, plain text line two, with \(parentheses\)",
    "1girl, solo, plain text line three",
], lines_out)
check("blank line skipped, no params", str(result["steps"]) == "-1", result["steps"])

print()
if fails:
    print(f"FAILED {len(fails)}/{checks}: {fails}")
    sys.exit(1)
print(f"ALL SERVER TESTS OK ({checks} checks)")