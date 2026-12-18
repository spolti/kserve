#!/usr/bin/env python3
"""Did a controller pod restart between two listings?

  restart_compare.py start.txt end.txt

Each file has one "<pod> restarts=<n> [<n> ...]" line per pod (one count per
container). Prints "same" when no container restarted and no pod was
replaced, otherwise "changed: <what>". A pod present only at the start went
away (an earlier rollout's old pod finishing its termination) and is not a
restart; a pod present only at the end replaced one during the window.
"""
import sys


def read(path):
    pods = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                name, _, rest = line.strip().partition(" restarts=")
                if name:
                    pods[name] = [int(x) for x in rest.split() if x.isdigit()]
    except OSError:
        pass
    return pods


start, end = read(sys.argv[1]), read(sys.argv[2])
changes = []
for pod, counts in end.items():
    if pod not in start:
        changes.append(f"{pod} appeared (restarts={' '.join(map(str, counts)) or '?'})")
    elif sum(counts) > sum(start[pod]):
        changes.append(f"{pod} restarts {sum(start[pod])} -> {sum(counts)}")
if not end:
    changes.append("no controller pod at the end")
gone = sorted(set(start) - set(end))
if changes:
    print("changed: " + "; ".join(changes))
else:
    print("same" + (f" (gone during the check, not a restart: {', '.join(gone)})" if gone else ""))
