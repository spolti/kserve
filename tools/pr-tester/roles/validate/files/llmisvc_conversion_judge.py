#!/usr/bin/env python3
"""Judge how LLMInferenceService status survives the v1alpha1 API version.

  llmisvc_conversion_judge.py crd     installed.json tree.json
      The v1alpha1 status schema of an installed CRD against the tree's
      (kubectl get -o json, and kubectl create --dry-run=client -o json).
      Prints {same, detail, installed_fields, tree_fields}.

  llmisvc_conversion_judge.py compare v1alpha2.json v1alpha1.json PATH...
      The same object read through both versions. PATH is slash-separated
      (status/workloads). Prints {paths: [{path, in_v1alpha2, in_v1alpha1,
      equal, v1alpha2, v1alpha1}], equal}.

  llmisvc_conversion_judge.py watch   watch.out PATH MARKER_PATH MARKER_VALUE
      The objects `kubectl get --watch -o json` printed (concatenated JSON
      documents) while a write went through v1alpha1. Prints {events,
      initial_has_path, marker_seen, marker_rv, missing: [rv...], lines:
      ["rv=.. path=set|MISSING marker=yes|no"]}.
"""
import json
import sys


def dig(doc, path):
    cur = doc
    for part in path.split("/"):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def present(value):
    return value not in (None, {}, [], "")


def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        return {"_error": f"{path}: {e}"}


def status_schema(crd):
    for v in crd.get("spec", {}).get("versions", []):
        if v.get("name") == "v1alpha1":
            return dig(v, "schema/openAPIV3Schema/properties/status") or {}
    return None


def crd(installed_path, tree_path):
    installed, tree = load(installed_path), load(tree_path)
    if "_error" in installed or "_error" in tree:
        return {"same": False, "detail": "could not read: " + (installed.get("_error") or tree.get("_error"))}
    a, b = status_schema(installed), status_schema(tree)
    if a is None or b is None:
        return {"same": False, "detail": "no v1alpha1 version in the " + ("installed" if a is None else "tree") + " CRD"}
    fa, fb = sorted((a.get("properties") or {}).keys()), sorted((b.get("properties") or {}).keys())
    same = a == b
    detail = ("the v1alpha1 status schema is the tree's" if same else
              "the v1alpha1 status schema differs from the tree's"
              + (f"; only installed: {sorted(set(fa) - set(fb))}" if set(fa) - set(fb) else "")
              + (f"; only in the tree: {sorted(set(fb) - set(fa))}" if set(fb) - set(fa) else "")
              + ("" if set(fa) != set(fb) else "; same fields, different field schemas"))
    return {"same": same, "detail": detail, "installed_fields": fa, "tree_fields": fb}


def compare(v2_path, v1_path, paths):
    v2, v1 = load(v2_path), load(v1_path)
    rows = []
    for p in paths:
        a, b = dig(v2, p), dig(v1, p)
        rows.append({"path": p, "in_v1alpha2": present(a), "in_v1alpha1": present(b),
                     "equal": a == b, "v1alpha2": a, "v1alpha1": b})
    return {"paths": rows, "equal": all(r["equal"] for r in rows),
            "errors": [d["_error"] for d in (v2, v1) if "_error" in d]}


def watch(out_path, path, marker_path, marker_value):
    try:
        text = open(out_path).read()
    except OSError as e:
        return {"events": 0, "error": str(e)}
    dec, i, docs = json.JSONDecoder(), 0, []
    while True:
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            break
        try:
            doc, i = dec.raw_decode(text, i)
        except ValueError:
            break  # a partial last document when the watch was stopped
        docs.append(doc)
    lines, missing, marker_rv = [], [], None
    for d in docs:
        rv = d.get("metadata", {}).get("resourceVersion", "?")
        has = present(dig(d, path))
        mark = str(dig(d, marker_path)) == marker_value
        if mark and marker_rv is None:
            marker_rv = rv
        if not has:
            missing.append(rv)
        lines.append(f"rv={rv} {path}={'set' if has else 'MISSING'} marker={'yes' if mark else 'no'}")
    return {"events": len(docs), "initial_has_path": bool(docs) and present(dig(docs[0], path)),
            "marker_seen": marker_rv is not None, "marker_rv": marker_rv, "missing": missing, "lines": lines}


def main(argv):
    mode = argv[1] if len(argv) > 1 else ""
    if mode == "crd" and len(argv) == 4:
        res = crd(argv[2], argv[3])
    elif mode == "compare" and len(argv) >= 5:
        res = compare(argv[2], argv[3], argv[4:])
    elif mode == "watch" and len(argv) == 6:
        res = watch(*argv[2:6])
    else:
        sys.exit(__doc__)
    print(json.dumps(res, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv)
