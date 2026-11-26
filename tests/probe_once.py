import json
import time
import urllib.request
import uuid

BASE = "http://127.0.0.1:8188"


def post(path, payload):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    return json.load(urllib.request.urlopen(req))


def queue(inputs, label="ci_probe"):
    graph = {
        "1": {"class_type": "StructuredPromptBatch", "inputs": inputs},
        "2": {"class_type": "PreviewAny", "inputs": {"source": ["1", 5]}},
        "3": {"class_type": "PreviewAny", "inputs": {"source": ["1", 0]}},
    }
    pid = post("/prompt", {"prompt": graph, "client_id": f"spb-{uuid.uuid4()}"})["prompt_id"]
    for _ in range(120):
        hist = json.load(urllib.request.urlopen(f"{BASE}/history/{pid}"))
        if pid in hist:
            return hist[pid]
        time.sleep(0.4)
    raise SystemExit("timeout waiting for history")


inputs = {
    "file_path": "spb_test.txt",
    "groups": "all",
    "label": "ci_probe",
    "resume": "从头",
    "order": "顺序",
    "on_end": "停止",
    "seed": 0,
}
h = queue(inputs)
print(json.dumps(h.get("outputs", {}), ensure_ascii=False, indent=1))
print("status:", json.dumps(h.get("status", {}), ensure_ascii=False))