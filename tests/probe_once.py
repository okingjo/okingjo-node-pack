"""Queue a single run and dump the raw outputs. Handy while debugging."""
import json
import time
import urllib.request
import uuid

BASE = "http://127.0.0.1:8188"
NODE = "OKP_StructuredPromptBatch"


def post(path, payload):
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    return json.load(urllib.request.urlopen(request))


graph = {
    "1": {
        "class_type": NODE,
        "inputs": {
            "file_path": "spb_test.txt",
            "groups": "all",
            "label": "probe",
            "start_from": "beginning",
            "start_index": 1,
            "order": "sequential",
            "on_end": "stop",
            "seed": 0,
        },
    },
    "2": {"class_type": "PreviewAny", "inputs": {"source": ["1", 5]}},
    "3": {"class_type": "PreviewAny", "inputs": {"source": ["1", 0]}},
}

prompt_id = post("/prompt", {"prompt": graph, "client_id": f"okp-{uuid.uuid4()}"})["prompt_id"]
for _ in range(120):
    with urllib.request.urlopen(f"{BASE}/history/{prompt_id}") as response:
        history = json.load(response)
    if prompt_id in history:
        print(json.dumps(history[prompt_id].get("outputs", {}), ensure_ascii=False, indent=1))
        print("status:", json.dumps(history[prompt_id].get("status", {}), ensure_ascii=False))
        break
    time.sleep(0.4)
else:
    raise SystemExit("timeout waiting for history")