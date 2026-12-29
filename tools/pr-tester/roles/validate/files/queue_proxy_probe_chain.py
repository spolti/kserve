#!/usr/bin/env python3
"""Judge the readiness chain queue-proxy => agent => user container in one Pod.

  queue_proxy_probe_chain.py --qp-path PATH --agent-kind KIND [--agent-scheme S] [--agent-path P] < pod.json

queue-proxy's SERVING_READINESS_PROBE must target the agent port as an HTTP
GET (scheme HTTP, "K-Network-Probe: queue", path PATH) with nothing left on
the user port; the agent's own SERVING_READINESS_PROBE must still be the
original probe on the user port (KIND httpGet|tcpSocket, scheme S, path P).

Prints one JSON line {rows: [{id, ok, detail}], user_port}, then readable lines.
"""
import argparse
import json
import sys

AGENT_PORT = "9081"


def env_of(container):
    return {e.get("name"): e.get("value") for e in (container or {}).get("env") or []}


def probes_of(raw):
    if not raw or not raw.strip():
        return [], "not set"
    try:
        parsed = json.loads(raw)
    except ValueError as e:
        return [], f"not JSON: {e}"
    items = parsed if isinstance(parsed, list) else [parsed]
    return [p for p in items if isinstance(p, dict)], ""


def kind_port(probe):
    for kind in ("httpGet", "tcpSocket", "grpc"):
        if isinstance(probe.get(kind), dict):
            return kind, str(probe[kind].get("port"))
    return ("exec" if "exec" in probe else "unknown"), None


def describe(probe):
    kind, port = kind_port(probe)
    if kind == "httpGet":
        h = probe["httpGet"]
        headers = ",".join(f"{x.get('name')}: {x.get('value')}" for x in h.get("httpHeaders") or [])
        return f"httpGet {h.get('scheme') or 'HTTP'} :{port}{h.get('path') or '/'} headers=[{headers}]"
    return f"{kind} :{port}" if port else kind


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qp-path", required=True)
    ap.add_argument("--agent-kind", required=True)
    ap.add_argument("--agent-scheme", default="")
    ap.add_argument("--agent-path", default="")
    a = ap.parse_args()

    pod = json.load(sys.stdin)
    cs = {c.get("name"): c for c in pod.get("spec", {}).get("containers", [])}
    qp_env, agent_env = env_of(cs.get("queue-proxy")), env_of(cs.get("agent"))
    agent_args = (cs.get("agent") or {}).get("args") or []
    user_port = (agent_args[agent_args.index("--component-port") + 1]
                 if "--component-port" in agent_args and agent_args.index("--component-port") + 1 < len(agent_args) else None)
    qp_probes, qp_err = probes_of(qp_env.get("SERVING_READINESS_PROBE"))
    ag_probes, ag_err = probes_of(agent_env.get("SERVING_READINESS_PROBE"))
    rows, lines = [], [f"containers: {' '.join(cs)}", f"user port (agent --component-port): {user_port}",
                       f"queue-proxy USER_PORT={qp_env.get('USER_PORT')}",
                       f"queue-proxy SERVING_READINESS_PROBE={qp_env.get('SERVING_READINESS_PROBE')}",
                       f"agent SERVING_READINESS_PROBE={agent_env.get('SERVING_READINESS_PROBE')}"]

    if "agent" not in cs or "queue-proxy" not in cs:
        why = "no agent" if "agent" not in cs else "no queue-proxy"
        print(json.dumps({"rows": [{"id": "pair", "ok": False, "detail": f"{why} container in the pod"}], "user_port": user_port}))
        print("\n".join(lines))
        return

    on_agent = [p for p in qp_probes if kind_port(p)[1] == AGENT_PORT]
    on_user = [p for p in qp_probes if user_port and kind_port(p)[1] == user_port]
    rows.append({"id": "qp-on-agent-port",
                 "ok": bool(on_agent) and not on_user,
                 "detail": (f"queue-proxy SERVING_READINESS_PROBE {qp_err}" if qp_err
                            else f"still on the user port {user_port}: " + "; ".join(map(describe, on_user)) if on_user
                            else "no probe on the agent port: " + ("; ".join(map(describe, qp_probes)) or "none") if not on_agent
                            else "on the agent port: " + "; ".join(map(describe, on_agent)))})

    if on_agent:
        p = on_agent[0]
        h = p.get("httpGet") if isinstance(p.get("httpGet"), dict) else None
        problems = []
        if h is None:
            problems.append(f"{kind_port(p)[0]}, not httpGet (a TCP check only shows the agent is listening)")
        else:
            if (h.get("scheme") or "HTTP").upper() != "HTTP":
                problems.append(f"scheme {h.get('scheme')} (the agent serves plain HTTP)")
            if not any((x.get("name") or "").lower() == "k-network-probe" and x.get("value") == "queue"
                       for x in h.get("httpHeaders") or []):
                problems.append("no K-Network-Probe: queue header (the agent's health handler answers 400)")
            if (h.get("path") or "/") != a.qp_path:
                problems.append(f"path {h.get('path') or '/'}, expected {a.qp_path}")
        rows.append({"id": "qp-probe-form", "ok": not problems,
                     "detail": describe(p) if not problems else describe(p) + ": " + "; ".join(problems)})
    else:
        rows.append({"id": "qp-probe-form", "ok": False, "blocked": True,
                     "detail": "blocked: no probe on the agent port (see qp-on-agent-port)"})

    orig = [p for p in ag_probes if user_port and kind_port(p)[1] == user_port]
    problems = []
    if ag_err:
        problems.append(f"agent SERVING_READINESS_PROBE {ag_err}")
    elif not orig:
        problems.append(f"no probe on the user port {user_port}: " + ("; ".join(map(describe, ag_probes)) or "none"))
    else:
        p = orig[0]
        kind = kind_port(p)[0]
        if kind != a.agent_kind:
            problems.append(f"{kind}, expected {a.agent_kind}")
        elif kind == "httpGet":
            h = p["httpGet"]
            if a.agent_scheme and (h.get("scheme") or "HTTP").upper() != a.agent_scheme.upper():
                problems.append(f"scheme {h.get('scheme') or 'HTTP'}, expected {a.agent_scheme}")
            if a.agent_path and (h.get("path") or "/") != a.agent_path:
                problems.append(f"path {h.get('path') or '/'}, expected {a.agent_path}")
    rows.append({"id": "agent-keeps-original", "ok": not problems,
                 "detail": (describe(orig[0]) if orig else "") + ("" if not problems else (": " if orig else "") + "; ".join(problems))})

    print(json.dumps({"rows": rows, "user_port": user_port}))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
