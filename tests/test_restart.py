"""Resume across a restart, and re-anchoring after the file is edited.

  1) python3 tests/test_restart.py a      # run 2 items
  2) docker restart comfyui-cu130         # really restart
  3) python3 tests/test_restart.py b      # should continue at item 3
  4) python3 tests/test_restart.py edit   # content anchor after the file changed
"""
import glob
import json
import os
import sys
import time
import urllib.request
import uuid

BASE = "http://127.0.0.1:8188"
NODE = "OKP_StructuredPromptBatch"
STATE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "spb"
)
INPUT_DIR = "D:/ComfyUI/storage-user/input"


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
    }
    prompt_id = post("/prompt", {"prompt": graph, "client_id": f"okp-{uuid.uuid4()}"})["prompt_id"]
    for _ in range(150):
        history = get(f"/history/{prompt_id}")
        if prompt_id in history:
            outputs = history[prompt_id].get("outputs", {})
            return {
                "meta": json.loads(outputs.get("2", {}).get("text", ["{}"])[0]),
                "positive": outputs.get("3", {}).get("text", [""])[0],
            }
        time.sleep(0.3)
    raise SystemExit("history timeout")


def inputs(label, **overrides):
    values = {
        "file_path": "spb_test.txt", "groups": "all", "label": label,
        "start_from": "continue", "start_index": 1,
        "order": "sequential", "on_end": "stop", "seed": 0,
    }
    values.update(overrides)
    return values


def clean(prefix):
    for path in glob.glob(os.path.join(STATE_DIR, prefix + "*.json")):
        os.remove(path)


phase = sys.argv[1]

if phase == "a":
    clean("rs")
    for i in range(2):
        result = queue(inputs("rs", start_from="beginning" if i == 0 else "continue"))
        print(f"  run{i + 1}: index={result['meta'].get('index')} group={result['meta'].get('group')}")
    state = get("/okp/spb/state?label=rs")["state"]
    print("  state before restart:", {k: state.get(k) for k in ("cursor", "total", "done")})
    print("PHASE A OK")

elif phase == "b":
    result = queue(inputs("rs"))
    ok = result["meta"].get("index") == 3 and result["meta"].get("group") == "夏日海滩"
    print(f"  resumed: index={result['meta'].get('index')} group={result['meta'].get('group')}")
    print("PHASE B", "OK" if ok else "FAIL")
    sys.exit(0 if ok else 1)

elif phase == "edit":
    path = os.path.join(INPUT_DIR, "spb_edit.txt")
    base = {"groups": [{"name": "editing", "items": ["item A", "item B", "item C", "item D"]}]}
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(base, handle, ensure_ascii=False)
    clean("ed")
    first = queue(inputs("ed", file_path="spb_edit.txt", start_from="beginning"))
    second = queue(inputs("ed", file_path="spb_edit.txt"))
    print("  before edit:", first["positive"], "|", second["positive"])
    base["groups"][0]["items"].insert(0, "item NEW")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(base, handle, ensure_ascii=False)
    third = queue(inputs("ed", file_path="spb_edit.txt"))
    print("  after edit :", third["positive"], "index", third["meta"].get("index"),
          "total", third["meta"].get("total"))
    ok = third["positive"] == "item C"
    print("PHASE EDIT", "OK (re-anchored to item C)" if ok else f"FAIL (got {third['positive']})")
    sys.exit(0 if ok else 1)
else:
    raise SystemExit("usage: a | b | edit")