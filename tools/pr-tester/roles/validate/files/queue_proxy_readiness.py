#!/usr/bin/env python3
"""Judge where queue-proxy's readiness probe points in a pod with the agent.

Reads one Pod as JSON on stdin; with --list, a PodList. With the agent sidecar injected, queue-proxy
forwards to the agent (USER_PORT=9081). Its readiness probe
(SERVING_READINESS_PROBE, one probe or a list) must then target the agent
port too, as an HTTP GET carrying "K-Network-Probe: queue" (the agent's
health handler answers 400 without it, and runs the original probe against
the user container). A probe left on the user container's port (the agent's
--component-port) lets queue-proxy report ready before the agent listens.

Prints a JSON summary on the first line:
  {"agent": bool, "queue_proxy": bool, "user_port_env": str|null,
   "component_port": str|null, "probe_env": bool,
   "on_component_port": [..], "on_agent_port": [..], "malformed": [..],
   "verdict": "ok" | "no-agent" | "no-queue-proxy" | "no-probe" |
              "probe-on-user-port" | "no-probe-on-agent-port" |
              "agent-probe-malformed" | "unparsable",
   "detail": "<one line>"}
followed by readable lines (containers, env, probes).

--list [--since RFC3339]: stdin is a PodList. Prints a JSON array on the first
line, one entry per pod that has both agent and queue-proxy:
  {"pod": "ns/name", "created": ts, "judged": bool, ...summary}
judged is false for pods created before --since (mutated by an earlier
webhook). Readable sections per pod follow.
"""
import json
import sys

AGENT_PORT = "9081"
PROBE_HEADER = "k-network-probe"


def port_of(probe):
    for kind in ("httpGet", "tcpSocket", "grpc"):
        action = probe.get(kind)
        if isinstance(action, dict) and "port" in action:
            return kind, str(action["port"])
    if "exec" in probe:
        return "exec", None
    return "unknown", None


def describe(probe):
    kind, port = port_of(probe)
    if kind == "httpGet":
        h = probe["httpGet"]
        headers = ",".join(f"{x.get('name')}: {x.get('value')}" for x in h.get("httpHeaders") or [])
        return f"httpGet {h.get('scheme') or 'HTTP'} :{port}{h.get('path') or '/'} headers=[{headers}]"
    return f"{kind} :{port}" if port else kind


def well_formed(probe):
    """A probe on the agent port must be an HTTP (not HTTPS) GET with K-Network-Probe: queue."""
    h = probe.get("httpGet")
    if not isinstance(h, dict):
        return False, "not an httpGet probe"
    if (h.get("scheme") or "HTTP").upper() != "HTTP":
        return False, f"scheme {h.get('scheme')} (the agent serves plain HTTP)"
    if not any(
        (x.get("name") or "").lower() == PROBE_HEADER and x.get("value") == "queue"
        for x in h.get("httpHeaders") or []
    ):
        return False, "no K-Network-Probe: queue header (the agent's health handler answers 400)"
    return True, ""


def analyze(pod):
    containers = pod.get("spec", {}).get("containers", [])
    by_name = {c.get("name"): c for c in containers}
    agent, qp = by_name.get("agent"), by_name.get("queue-proxy")
    out = {
        "agent": agent is not None,
        "queue_proxy": qp is not None,
        "user_port_env": None,
        "component_port": None,
        "probe_env": False,
        "on_component_port": [],
        "on_agent_port": [],
        "malformed": [],
        "verdict": "",
        "detail": "",
    }
    lines = ["containers: " + " ".join(by_name)]

    if agent:
        args = agent.get("args") or []
        if "--component-port" in args and args.index("--component-port") + 1 < len(args):
            out["component_port"] = args[args.index("--component-port") + 1]
        lines.append("agent args: " + " ".join(args))

    probes = []
    if qp:
        env = {e.get("name"): e.get("value") for e in qp.get("env") or []}
        out["user_port_env"] = env.get("USER_PORT")
        raw = env.get("SERVING_READINESS_PROBE")
        lines.append(f"queue-proxy USER_PORT={out['user_port_env']}")
        lines.append(f"queue-proxy SERVING_READINESS_PROBE={raw}")
        if raw and raw.strip():
            out["probe_env"] = True
            try:
                parsed = json.loads(raw)
                probes = parsed if isinstance(parsed, list) else [parsed]
                probes = [p for p in probes if isinstance(p, dict)]
            except ValueError as e:
                out["verdict"], out["detail"] = "unparsable", f"SERVING_READINESS_PROBE is not JSON: {e}"

    for p in probes:
        _, port = port_of(p)
        lines.append("  probe: " + describe(p))
        if port is not None and port == out["component_port"] and port != AGENT_PORT:
            out["on_component_port"].append(describe(p))
        elif port == AGENT_PORT:
            out["on_agent_port"].append(describe(p))
            ok, why = well_formed(p)
            if not ok:
                out["malformed"].append(f"{describe(p)}: {why}")

    if out["verdict"]:
        pass
    elif not out["agent"]:
        out["verdict"], out["detail"] = "no-agent", "no agent container in the pod"
    elif not out["queue_proxy"]:
        out["verdict"], out["detail"] = "no-queue-proxy", "no queue-proxy container (not a Knative pod)"
    elif not out["probe_env"]:
        out["verdict"], out["detail"] = "no-probe", "queue-proxy has no SERVING_READINESS_PROBE: nothing to retarget"
    elif out["on_component_port"]:
        out["verdict"] = "probe-on-user-port"
        out["detail"] = (
            f"probe still on the user container's port {out['component_port']} "
            f"while USER_PORT={out['user_port_env']}: {'; '.join(out['on_component_port'])}"
        )
    elif not out["on_agent_port"]:
        out["verdict"] = "no-probe-on-agent-port"
        out["detail"] = "no probe targets the agent port " + AGENT_PORT + ": " + "; ".join(describe(p) for p in probes)
    elif out["malformed"]:
        out["verdict"], out["detail"] = "agent-probe-malformed", "; ".join(out["malformed"])
    else:
        out["verdict"], out["detail"] = "ok", "; ".join(out["on_agent_port"])

    return out, lines


def main():
    data = json.load(sys.stdin)
    if "--list" not in sys.argv:
        out, lines = analyze(data)
        print(json.dumps(out))
        print("\n".join(lines))
        return
    since = sys.argv[sys.argv.index("--since") + 1] if "--since" in sys.argv else ""
    entries, sections = [], []
    for pod in data.get("items", []):
        out, lines = analyze(pod)
        if not (out["agent"] and out["queue_proxy"]):
            continue
        meta = pod.get("metadata", {})
        name = f"{meta.get('namespace')}/{meta.get('name')}"
        created = meta.get("creationTimestamp", "")
        judged = not since or created >= since
        entries.append({"pod": name, "created": created, "judged": judged, **out})
        note = "" if judged else f" (not judged: created before the webhook started at {since})"
        sections.append(f"### {name} created {created}{note}\nverdict: {out['verdict']}: {out['detail']}\n" + "\n".join(lines))
    print(json.dumps(entries))
    if not entries:
        print("No pod with both an agent and a queue-proxy container.")
    print("\n\n".join(sections))


if __name__ == "__main__":
    main()
