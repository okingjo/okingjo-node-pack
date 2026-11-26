"""断点续跑 / 文件改动重定位测试。

  1) python3 tests/test_restart.py a      # 跑 2 条
  2) docker restart comfyui-cu130         # 真的重启
  3) python3 tests/test_restart.py b      # 续跑，应接着第 3 条
  4) python3 tests/test_restart.py edit   # 文件被改后按锚点重定位
"""
import glob
import json
import os
import sys
import time
import urllib.request
import uuid

BASE = "http://127.0.0.1:8188"
HERE = os.path.dirname(os.path.abspath(__file__))
NODE_DIR = os.path.dirname(HERE)
STATE_DIR = os.path.join(NODE_DIR, "state")
EDIT_HOST = None  # 宿主机路径由 input 目录映射，用容器内名字即可


def post(path, payload):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    return json.load(urllib.request.urlopen(req))


def queue(inputs):
    graph = {
        "1": {"class_type": "StructuredPromptBatch", "inputs": inputs},
        "2": {"class_type": "PreviewAny", "inputs": {"source": ["1", 5]}},
        "3": {"class_type": "PreviewAny", "inputs": {"source": ["1", 0]}},
    }
    pid = post("/prompt", {"prompt": graph, "client_id": f"spb-{uuid.uuid4()}"})["prompt_id"]
    for _ in range(150):
        hist = json.load(urllib.request.urlopen(f"{BASE}/history/{pid}"))
        if pid in hist:
            out = hist[pid].get("outputs", {})
            return {
                "meta": json.loads(out.get("2", {}).get("text", ["{}"])[0]),
                "positive": out.get("3", {}).get("text", [""])[0],
            }
        time.sleep(0.3)
    raise SystemExit("history timeout")


def inputs(label, **kw):
    d = {"file_path": "spb_test.txt", "groups": "all", "label": label,
         "resume": "续跑", "order": "顺序", "on_end": "停止", "seed": 0}
    d.update(kw)
    return d


def clean(prefix):
    for f in glob.glob(os.path.join(STATE_DIR, prefix + "*.json")):
        os.remove(f)


phase = sys.argv[1]
if phase == "a":
    clean("rs")
    for i in range(2):
        r = queue(inputs("rs", resume="从头" if i == 0 else "续跑"))
        print(f"  run{i + 1}: index={r['meta'].get('index')} group={r['meta'].get('group')}")
    st = json.load(urllib.request.urlopen(f"{BASE}/spb/state?label=rs"))["state"]
    print("  state before restart:", {k: st.get(k) for k in ("cursor", "total", "done")})
    print("PHASE A OK")

elif phase == "b":
    r = queue(inputs("rs"))
    ok = r["meta"].get("index") == 3 and r["meta"].get("group") == "夏日海滩"
    print(f"  resumed: index={r['meta'].get('index')} group={r['meta'].get('group')}")
    print("PHASE B", "OK" if ok else "FAIL")
    sys.exit(0 if ok else 1)

elif phase == "edit":
    # 跑 2 条后，在文件最前面插一条新条目，游标应按锚点停在原来第 2 条之后
    src = "/d/ComfyUI/storage-user/input/spb_edit.txt"
    host = os.path.join(EDIT_HOST or "D:/ComfyUI/storage-user/input", "spb_edit.txt")
    base = {
        "groups": [
            {"name": "编辑组", "items": ["item A", "item B", "item C", "item D"]}
        ]
    }
    with open(host, "w", encoding="utf-8") as fh:
        json.dump(base, fh, ensure_ascii=False)
    clean("ed")
    a = queue(inputs("ed", file_path="spb_edit.txt", resume="从头"))
    b = queue(inputs("ed", file_path="spb_edit.txt"))
    print("  before edit:", a["positive"], "|", b["positive"])
    base["groups"][0]["items"].insert(0, "item NEW")
    with open(host, "w", encoding="utf-8") as fh:
        json.dump(base, fh, ensure_ascii=False)
    c = queue(inputs("ed", file_path="spb_edit.txt"))
    print("  after edit :", c["positive"], "idx", c["meta"].get("index"), "total", c["meta"].get("total"))
    ok = c["positive"] == "item C"
    print("PHASE EDIT", "OK (锚点重定位到 item C)" if ok else f"FAIL (got {c['positive']})")
    sys.exit(0 if ok else 1)
else:
    raise SystemExit("用法: a | b | edit")