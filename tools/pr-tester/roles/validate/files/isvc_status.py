#!/usr/bin/env python3
"""Summarize an InferenceService status read from stdin (kubectl get -o json).

The first line is a one-line outcome, for example:

    InvalidSpec (InvalidPredictorSpec): predictor has no container named "kserve-container"
    Ready=False ReconcileFailed: fails to reconcile predictor: Deployment.apps ... Duplicate value ...
    Ready=True

followed by every condition and the model status. When stdin is not JSON
(for example a NotFound error) it prints "not found: <text>".
"""
import json
import sys


def cond_line(c):
    text = "%s=%s" % (c.get("type", "?"), c.get("status", "?"))
    if c.get("reason"):
        text += " " + c["reason"]
    if c.get("message"):
        text += ": " + " ".join(c["message"].split())
    return text


def main():
    data = sys.stdin.read()
    try:
        obj = json.loads(data)
    except ValueError:
        print("not found: " + " ".join(data.split())[:300])
        return
    status = obj.get("status") or {}
    conds = status.get("conditions") or []
    model = status.get("modelStatus") or {}
    failure = model.get("lastFailureInfo") or {}

    if model.get("transitionStatus") == "InvalidSpec":
        summary = "InvalidSpec (%s): %s" % (failure.get("reason", "?"), failure.get("message", ""))
    else:
        ready = next((c for c in conds if c.get("type") == "Ready"), None)
        failing = next((c for c in conds if c.get("status") == "False"), None)
        if ready and ready.get("status") != "True" and failing:
            summary = cond_line(dict(failing, type="Ready", status=ready.get("status")))
        elif ready:
            summary = cond_line(ready)
        else:
            summary = "no conditions yet"
    print(summary)
    print("--- conditions")
    for c in conds:
        print(cond_line(c))
    print("--- modelStatus")
    print("transitionStatus=%s" % model.get("transitionStatus", ""))
    if failure:
        print("lastFailureInfo: %s: %s" % (failure.get("reason", ""), failure.get("message", "")))


if __name__ == "__main__":
    main()
