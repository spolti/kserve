#!/usr/bin/env python3
"""Summarize a LocalModelNamespaceCache (kubectl get ... -o json on stdin).

First line: "Ready=<status> <reason>: <message>" plus "; import record: <pvcUID>
at <time>" when status.sharedPVCImport is set, or "not found: <error>".
Then the conditions, status.sharedPVCImport and status.modelCopies.
"""
import json
import sys


def main():
    raw = sys.stdin.read()
    try:
        obj = json.loads(raw)
    except ValueError:
        print("not found: " + " ".join(raw.split())[:300])
        return
    status = obj.get("status", {})
    conds = status.get("conditions", [])
    ready = next((c for c in conds if c.get("type") == "Ready"), {})
    rec = status.get("sharedPVCImport") or {}
    line = "Ready={} {}: {}".format(ready.get("status", "Unknown"), ready.get("reason", "-"), ready.get("message", ""))
    if rec:
        line += "; import record: {}".format(", ".join("{}={}".format(k, v) for k, v in sorted(rec.items())))
    print(line)
    print()
    print("conditions:")
    for c in conds:
        print("  {}={} {}: {}".format(c.get("type"), c.get("status"), c.get("reason", ""), c.get("message", "")))
    print("sharedPVCImport: {}".format(json.dumps(rec) if rec else "none"))
    print("modelCopies: {}".format(json.dumps(status.get("modelCopies", {}))))


if __name__ == "__main__":
    main()
