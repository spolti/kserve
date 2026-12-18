#!/usr/bin/env python3
"""Compare the main container launch command of an installed
LLMInferenceServiceConfig with the same preset in the tree under test.

  llmisvc_preset_compare.py installed.json tree.json

Both files are JSON objects (kubectl get -o json, and kubectl create
--dry-run=client -o json of the tree's YAML). Prints one JSON line
{installed, tree, same, detail}, then a unified diff when they differ.
"""
import difflib
import json
import sys


def main_command(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    for c in doc.get("spec", {}).get("template", {}).get("containers", []):
        if c.get("name") == "main":
            return c.get("command") or []
    return None


installed, tree = main_command(sys.argv[1]), main_command(sys.argv[2])
if installed is None or tree is None:
    missing = [n for n, v in (("installed preset", installed), ("tree preset", tree)) if v is None]
    print(json.dumps({"installed": installed is not None, "tree": tree is not None, "same": False,
                      "detail": "could not read the main container command of the " + " and ".join(missing)}))
    sys.exit(0)

a, b = "\n".join(installed).splitlines(), "\n".join(tree).splitlines()
diff = list(difflib.unified_diff(a, b, "installed", "tree", lineterm="", n=1))
changed = [l for l in diff if l[:1] in "+-" and not l.startswith(("+++", "---")) and l[1:].strip()]
print(json.dumps({"installed": True, "tree": True, "same": not diff,
                  "detail": "identical (%d lines)" % len(a) if not diff
                  else "%d lines differ; first: %s" % (len(changed), changed[0] if changed else "?")}))
if diff:
    print()
    print("\n".join(diff))
