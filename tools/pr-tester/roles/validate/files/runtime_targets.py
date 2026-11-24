#!/usr/bin/env python3
"""Pick deployed InferenceServices to probe, one per runtime image.

Usage: runtime_targets.py ISVCS_JSON PODS_JSON NAMES MAX
  ISVCS_JSON, PODS_JSON  kubectl get inferenceservices / pods -o json
  NAMES                  comma-separated InferenceService names, or "" for all
  MAX                    how many distinct runtime images to probe at most

Prints JSON: {"targets": [{isvc, pod, image}], "skipped": [{isvc, reason}]}.
A target is a Ready InferenceService with a Running predictor pod that has a
kserve-container; InferenceServices sharing a kserve-container image with an
earlier target are skipped, since the probe would test the same SDK twice.
"""

import json
import sys

isvcs = json.load(open(sys.argv[1])).get("items", [])
pods = json.load(open(sys.argv[2])).get("items", [])
names = [n.strip() for n in sys.argv[3].split(",") if n.strip()]
limit = int(sys.argv[4])

targets, skipped, images = [], [], set()
found = {i["metadata"]["name"] for i in isvcs}
for n in names:
    if n not in found:
        skipped.append({"isvc": n, "reason": "not found in the test namespace"})

for isvc in sorted(isvcs, key=lambda i: i["metadata"]["name"]):
    name = isvc["metadata"]["name"]
    if names and name not in names:
        continue
    ready = [c for c in isvc.get("status", {}).get("conditions", []) if c.get("type") == "Ready"]
    if not ready or ready[0].get("status") != "True":
        skipped.append({"isvc": name, "reason": "not Ready: " + (ready[0].get("message", "") if ready else "no Ready condition")})
        continue
    pod = next((p for p in pods
                if p["metadata"].get("labels", {}).get("serving.kserve.io/inferenceservice") == name
                and p["metadata"].get("labels", {}).get("component", "predictor") == "predictor"
                and p.get("status", {}).get("phase") == "Running"
                and any(c["name"] == "kserve-container" for c in p["spec"].get("containers", []))), None)
    if pod is None:
        skipped.append({"isvc": name, "reason": "no Running predictor pod with a kserve-container"})
        continue
    image = next(c["image"] for c in pod["spec"]["containers"] if c["name"] == "kserve-container")
    if image in images:
        skipped.append({"isvc": name, "reason": f"same runtime image as an earlier target ({image})"})
        continue
    if len(targets) >= limit:
        skipped.append({"isvc": name, "reason": f"limit of {limit} runtime images reached (rt_max_isvcs)"})
        continue
    images.add(image)
    targets.append({"isvc": name, "pod": pod["metadata"]["name"], "image": image})

print(json.dumps({"targets": targets, "skipped": skipped}))
