#!/usr/bin/env python3
"""Local model cache state of one InferenceService.

Usage: spvc_isvc_state.py ISVC_NAME DIR
DIR holds isvc.json, pods.json and events.json (kubectl get ... -o json).

Prints one JSON object on the first line:
  {"ready": bool, "status": "<Ready condition summary>",
   "cache": "<internal.serving.kserve.io/localmodel label>",
   "cache_ns": "...", "pvc": "<localmodel-pvc-name annotation>",
   "policy": "<internal localmodel-cache-policy>", "wait_intent": bool,
   "pods": [{"name", "phase", "init": [...], "claims": [...]}],
   "held": ["<FailedCreate message from the pod webhook>", ...]}
followed by a readable report.
"""
import json
import os
import sys

P = "internal.serving.kserve.io/"


def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def main():
    name, d = sys.argv[1], sys.argv[2]
    isvc = load(os.path.join(d, "isvc.json"))
    pods = load(os.path.join(d, "pods.json")).get("items", [])
    events = load(os.path.join(d, "events.json")).get("items", [])
    meta = isvc.get("metadata", {})
    labels, ann = meta.get("labels", {}) or {}, meta.get("annotations", {}) or {}
    conds = isvc.get("status", {}).get("conditions", [])
    ready = next((c for c in conds if c.get("type") == "Ready"), {})
    failing = next((c for c in conds if c.get("status") == "False" and c.get("message")), {})
    status = "Ready=" + ready.get("status", "Unknown")
    if ready.get("status") != "True" and failing:
        status += " {}: {}".format(failing.get("reason", ""), failing.get("message", ""))
    pod_rows = []
    for p in pods:
        spec = p.get("spec", {})
        pod_rows.append({
            "name": p["metadata"]["name"],
            "phase": p.get("status", {}).get("phase", ""),
            "init": [c["name"] for c in spec.get("initContainers", [])],
            "claims": [v["persistentVolumeClaim"]["claimName"] for v in spec.get("volumes", [])
                       if "persistentVolumeClaim" in v],
        })
    held = []
    for e in events:
        if e.get("reason") != "FailedCreate":
            continue
        if not e.get("involvedObject", {}).get("name", "").startswith(name + "-predictor"):
            continue
        msg = " ".join(e.get("message", "").split())
        if "local model cache" in msg or "LocalModelNamespaceCache" in msg:
            if msg not in held:
                held.append(msg)
    out = {
        "ready": ready.get("status") == "True",
        "status": status,
        "cache": labels.get(P + "localmodel", ""),
        "cache_ns": labels.get(P + "localmodel-namespace", ""),
        "pvc": ann.get(P + "localmodel-pvc-name", ""),
        "policy": ann.get(P + "localmodel-cache-policy", ""),
        "wait_intent": ann.get(P + "localmodel-cache-wait-import", "") == "true",
        "pods": pod_rows,
        "held": held,
    }
    print(json.dumps(out))
    print()
    print("InferenceService {}: {}".format(name, status))
    print("binding: cache={} namespace={} pvc={} policy={} wait-intent={}".format(
        out["cache"] or "-", out["cache_ns"] or "-", out["pvc"] or "-", out["policy"] or "-", out["wait_intent"]))
    print("pods:")
    for r in pod_rows:
        print("  {} {} init=[{}] claims=[{}]".format(r["name"], r["phase"], " ".join(r["init"]), " ".join(r["claims"])))
    if not pod_rows:
        print("  none")
    print("pod creations rejected by the local model cache gate:")
    for m in held:
        print("  " + m)
    if not held:
        print("  none")


if __name__ == "__main__":
    main()
