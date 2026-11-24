#!/usr/bin/env python3
"""Summarize controller panics found in a log excerpt.

Usage: panic_summary.py <file>

Reads lines that matched the panic regex (JSON controller-runtime logs,
optionally prefixed by "N:" from grep -n and "[pod/...]" from kubectl
--prefix) and prints one line per distinct panic:

    TrainedModel kserve-pr-test/cp-tm-memory: panic: runtime error: invalid
    memory address or nil pointer dereference at
    utils.IsMemoryResourceAvailable (utils.go:92)  [seen 6 times]

controller-runtime logs "Observed a panic" with the object and the stack
trace; the first frame inside github.com/kserve/kserve names the code that
panicked. Lines that are not structured panic records are printed as-is
(deduplicated, truncated) when no structured record was found, so a panic in
a non-JSON log is never hidden. Prints nothing when the file has no panics.
"""
import json
import re
import sys
from collections import OrderedDict

KSERVE_PREFIX = "github.com/kserve/kserve/"


def kserve_frame(stack):
    lines = stack.split("\n")
    for i, line in enumerate(lines):
        line = line.strip()
        if line.startswith(KSERVE_PREFIX) and i + 1 < len(lines):
            # Drop the argument list only: "pkg.(*Type).Method(0x1, ...)"
            # keeps its receiver.
            func = line[:line.rfind("(")] if line.endswith(")") else line
            func = func.rsplit("/", 1)[-1]
            loc = lines[i + 1].strip().split(" ")[0].rsplit("/", 1)[-1]
            return "%s (%s)" % (func, loc)
    return ""


def summarize(line):
    start = line.find("{")
    if start < 0:
        return None
    try:
        rec = json.loads(line[start:])
    except ValueError:
        return None
    if not isinstance(rec, dict) or rec.get("msg") != "Observed a panic":
        return None
    kind = rec.get("controllerKind") or "object"
    obj = rec.get(kind) if isinstance(rec.get(kind), dict) else {}
    name = rec.get("name") or obj.get("name") or "?"
    ns = rec.get("namespace") or obj.get("namespace") or ""
    where = kserve_frame(rec.get("stacktrace", ""))
    text = "%s %s%s: panic: %s" % (kind, ns + "/" if ns else "", name, rec.get("panic", "?"))
    return text + (" at " + where if where else "")


def main(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [l.rstrip("\n") for l in f if l.strip()]
    except OSError:
        return
    structured = OrderedDict()
    raw = OrderedDict()
    for line in lines:
        s = summarize(line)
        if s:
            structured[s] = structured.get(s, 0) + 1
        else:
            r = re.sub(r"^\d+:", "", line).strip()[:300]
            raw[r] = raw.get(r, 0) + 1
    out = structured if structured else raw
    for text, count in out.items():
        print(text + ("  [seen %d times]" % count if count > 1 else ""))


if __name__ == "__main__":
    main(sys.argv[1])
