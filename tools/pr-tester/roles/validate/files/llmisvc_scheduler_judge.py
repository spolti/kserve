#!/usr/bin/env python3
"""Judge the rendered scheduler of an LLMInferenceService.

  llmisvc_scheduler_judge.py --deployment d.json --llmisvc l.json --events e.json \
      [--event-reason MetricsSchemeNotApplied]

Inputs are kubectl -o json output; an empty or unreadable file means the
object does not exist. Prints one JSON object:
  deployment      the scheduler Deployment exists
  command, args   of its "main" container
  env             env var names of "main"
  secure_serving  --secure-serving=true is on the command line
  metrics_flags   --model-server-metrics-* entries left on the command line
  config_file     value of a --config-file flag (either form), or null
  config_text     a --config-text flag is present
  config_text_scheme  scheme of the metrics-data-source plugin in the
                  --config-text YAML, or null
  scheduler       SchedulerWorkloadReady {status, reason, message}, {} if absent
  conditions      every condition, one "Type=Status Reason: message" line each
  events          count of events with --event-reason (counts aggregated)
  event_message   message of the latest such event, or ""
"""
import argparse
import json
import re

CONFIG_FILE = ("--config-file", "-config-file", "--configFile", "-configFile")
CONFIG_TEXT = ("--config-text", "-config-text", "--configText", "-configText")


def load(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def flag_value(args, names):
    """Value of the first flag in names, as its own arg or after '='."""
    for i, a in enumerate(args):
        name, eq, value = a.partition("=")
        if name in names:
            if eq:
                return value
            return args[i + 1] if i + 1 < len(args) else ""
    return None


def metrics_scheme(config_text):
    """scheme parameter of the metrics-data-source plugin, read without YAML.

    Splits the config into list items and reads the item that declares the
    plugin, so the key order of the item does not matter (serializers put
    parameters before type)."""
    for item in re.split(r"\n(?=\s*-\s)", config_text):
        if re.search(r"type:\s*['\"]?metrics-data-source['\"]?", item):
            s = re.search(r"scheme:\s*['\"]?([A-Za-z]+)", item)
            return s.group(1) if s else None
    return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--deployment", required=True)
    p.add_argument("--llmisvc", required=True)
    p.add_argument("--events", required=True)
    p.add_argument("--event-reason", default="MetricsSchemeNotApplied")
    a = p.parse_args()

    out = {"deployment": False, "command": [], "args": [], "env": [], "secure_serving": False,
           "metrics_flags": [], "config_file": None, "config_text": False, "config_text_scheme": None,
           "scheduler": {}, "conditions": [], "events": 0, "event_message": ""}

    d = load(a.deployment)
    if isinstance(d, dict) and d.get("kind") == "Deployment":
        out["deployment"] = True
        for c in d.get("spec", {}).get("template", {}).get("spec", {}).get("containers", []):
            if c.get("name") != "main":
                continue
            cmd, args = c.get("command") or [], c.get("args") or []
            line = cmd + args
            out.update(command=cmd, args=args,
                       env=[e.get("name") for e in c.get("env") or []],
                       secure_serving="--secure-serving=true" in line,
                       metrics_flags=[x for x in line if x.lstrip("-").startswith("model-server-metrics-")],
                       config_file=flag_value(line, CONFIG_FILE))
            text = flag_value(line, CONFIG_TEXT)
            out["config_text"] = text is not None
            out["config_text_scheme"] = metrics_scheme(text) if text else None

    s = load(a.llmisvc)
    if isinstance(s, dict):
        for c in s.get("status", {}).get("conditions", []) or []:
            out["conditions"].append("%s=%s %s: %s" % (c.get("type"), c.get("status"),
                                                       c.get("reason", ""), c.get("message", "")))
            if c.get("type") == "SchedulerWorkloadReady":
                out["scheduler"] = {k: c.get(k, "") for k in ("status", "reason", "message")}

    e = load(a.events)
    latest = ""
    if isinstance(e, dict):
        for item in e.get("items", []):
            if item.get("reason") != a.event_reason:
                continue
            n = max(item.get("count") or 0, (item.get("series") or {}).get("count") or 0, 1)
            out["events"] += n
            ts = item.get("lastTimestamp") or item.get("eventTime") or ""
            if ts >= latest:
                latest, out["event_message"] = ts, item.get("message", "")

    print(json.dumps(out))


main()
