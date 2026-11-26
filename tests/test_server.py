"""端到端行为测试：真的往 /prompt 排队，读 /history 校验。

用法（宿主机）：python3 tests/test_server.py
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
STATE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state")

fails = []
checks = 0


def check(name, cond, extra=""):
    global checks
    checks += 1
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {extra}")
        fails.append(name)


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
        "4": {"class_type": "PreviewAny", "inputs": {"source": ["1", 2]}},
        "5": {"class_type": "PreviewAny", "inputs": {"source": ["1", 3]}},
        "6": {"class_type": "PreviewAny", "inputs": {"source": ["1", 4]}},
    }
    pid = post("/prompt", {"prompt": graph, "client_id": f"spb-{uuid.uuid4()}"})["prompt_id"]
    for _ in range(150):
        hist = json.load(urllib.request.urlopen(f"{BASE}/history/{pid}"))
        if pid in hist:
            entry = hist[pid]
            if entry.get("status", {}).get("status_str") == "error":
                raise SystemExit(f"执行报错: {json.dumps(entry['status'], ensure_ascii=False)[:400]}")
            out = entry.get("outputs", {})
            meta = json.loads(out.get("2", {}).get("text", ["{}"])[0])
            positive = out.get("3", {}).get("text", [""])[0]
            steps = out.get("4", {}).get("text", [None])[0]
            width = out.get("5", {}).get("text", [None])[0]
            height = out.get("6", {}).get("text", [None])[0]
            return {"meta": meta, "positive": positive, "steps": steps,
                    "width": width, "height": height}
        time.sleep(0.3)
    raise SystemExit("waiting history timeout")


def base_inputs(**kw):
    d = {
        "file_path": "spb_test.txt",
        "groups": "all",
        "label": kw.pop("label", "ci"),
        "resume": "续跑",
        "order": "顺序",
        "on_end": "停止",
        "seed": 0,
    }
    d.update(kw)
    return d


def reset_all():
    for f in glob.glob(os.path.join(STATE_DIR, "*.json")):
        if "ci" in os.path.basename(f):
            os.remove(f)


print("== 场景 1：顺序 + 停止（4 条，跑 5 次）==")
reset_all()
seq = []
for i in range(5):
    r = queue(base_inputs(label="ci_seq", resume="从头" if i == 0 else "续跑"))
    seq.append((r["meta"].get("index"), r["meta"].get("group"), r["positive"], r["meta"].get("done")))
check("第1条", seq[0][0] == 1 and seq[0][1] == "白裙舞台", seq[0][:2])
check("第2条内容正确", seq[1][0] == 2 and "cowboy shot" in seq[1][2], seq[1][2][:60])
check("跨组到第3条", seq[2][0] == 3 and seq[2][1] == "夏日海滩", seq[2][:2])
check("第4条", seq[3][0] == 4, seq[3][:2])
check("第5次耗尽→空且 done", seq[4][3] is True and seq[4][2] == "", seq[4][:2])

print("== 场景 2：只跑第 2 组 ==")
reset_all()
r = queue(base_inputs(label="ci_g2", groups="2", resume="从头"))
check("组过滤", r["meta"]["group"] == "夏日海滩" and r["meta"]["total"] == 2, r["meta"])
check("未指定 size → width/height=-1", str(r["width"]) == "-1" and str(r["height"]) == "-1",
      (r["width"], r["height"]))

print("== 场景 3：顺序里的第二条带 steps/size ==")
reset_all()
queue(base_inputs(label="ci_meta", resume="从头"))
r = queue(base_inputs(label="ci_meta"))
check("steps=30", str(r["steps"]) == "30", r["steps"])
check("size 拆成 1024x1536", (str(r["width"]), str(r["height"])) == ("1024", "1536"),
      (r["width"], r["height"]))
check("组内序号", r["meta"]["item_index"] == 2 and r["meta"]["group_total"] == 2, r["meta"])

print("== 场景 4：循环 ==")
reset_all()
loops = []
for i in range(3):
    r = queue(base_inputs(label="ci_loop", groups="2", on_end="循环",
                          resume="从头" if i == 0 else "续跑"))
    loops.append(r["meta"]["index"])
check("循环 1→2→1", loops == [1, 2, 1], loops)

print("== 场景 5：停在最后一条 ==")
reset_all()
stay = []
for i in range(3):
    r = queue(base_inputs(label="ci_stay", groups="2", on_end="停在最后一条",
                          resume="从头" if i == 0 else "续跑"))
    stay.append(r["meta"]["index"])
check("停在最后一条 1→2→2", stay == [1, 2, 2], stay)

print("== 场景 6：打乱（同 seed 可复现，且条目齐全）==")
reset_all()
def shuffled(label):
    reset_all()
    out = []
    for i in range(4):
        r = queue(base_inputs(label=label, order="组内打乱", seed=7,
                              resume="从头" if i == 0 else "续跑"))
        out.append(r["positive"])
    return out

a = shuffled("ci_shuf")
b = shuffled("ci_shuf2")
check("同 seed 序列一致", a == b, (a, b))
check("四条都出现过", len(set(a)) == 4, a)

print("== 场景 7：极简文件（纯数组，无任何配置）==")
reset_all()
r = queue(base_inputs(label="ci_min", file_path="spb_minimal.txt", resume="从头"))
check("字符串条目可用", r["positive"] == "1girl, solo, minimal fixture one", r["positive"])
check("未指定 steps → -1", str(r["steps"]) == "-1", r["steps"])
r = queue(base_inputs(label="ci_min", file_path="spb_minimal.txt"))
check("第二条第 20 步", str(r["steps"]) == "20", r["steps"])

print("== 场景 8：错误路径不炸队列 ==")
reset_all()
r = queue(base_inputs(label="ci_err", file_path="no_such_file.json", resume="从头"))
check("空输出 + error", r["positive"] == "" and "error" in r["meta"], r["meta"])

print("== 场景 9：/spb/read 与 /spb/state ==")
reset_all()
queue(base_inputs(label="ci_state", file_path="spb_minimal.txt", resume="从头"))
queue(base_inputs(label="ci_state", file_path="spb_minimal.txt"))
with urllib.request.urlopen(f"{BASE}/spb/read?path={urllib.parse.quote('spb_test.txt')}") as fh:
    rd = json.load(fh)
check("read 组数=2 总条数=4", len(rd["groups"]) == 2 and rd["total"] == 4, rd)
with urllib.request.urlopen(f"{BASE}/spb/state?label=ci_state") as fh:
    payload = json.load(fh)
st = payload["state"]
check("state 记录游标=2", st.get("cursor") == 2 and st.get("path", "").endswith("spb_minimal.txt"),
      (st.get("cursor"), st.get("path"), payload.get("slot_file")))
with urllib.request.urlopen(f"{BASE}/spb/reset?label=ci_state") as fh:
    after = json.load(fh)["state"]
check("reset 归零", after.get("cursor") == 0, after)

print()
if fails:
    print(f"FAILED {len(fails)}/{checks}: {fails}")
    sys.exit(1)
print(f"ALL SERVER TESTS OK ({checks} checks)")