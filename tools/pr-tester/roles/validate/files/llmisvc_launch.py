#!/usr/bin/env python3
"""What an LLMInferenceService workload hands to vLLM.

Reads the workload Deployment (JSON) and the main container's log, in which
the stub vllm printed "STUB-VLLM-SERVE-ARGS <json list>" when the launch
script exec'd `vllm serve`. Prints one JSON line, then a readable report.

  llmisvc_launch.py --deployment deployment.json --log main.log
"""
import argparse
import json

MARK = "STUB-VLLM-SERVE-ARGS "


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--deployment", required=True)
    p.add_argument("--log", required=True)
    a = p.parse_args()

    try:
        dep = json.loads(read(a.deployment) or "{}")
    except ValueError:
        dep = {}
    containers = dep.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])
    main_c = next((c for c in containers if c.get("name") == "main"), None)

    log = read(a.log)
    serve = None
    for line in log.splitlines():
        i = line.find(MARK)
        if i >= 0:
            try:
                serve = json.loads(line[i + len(MARK):])
            except ValueError:
                pass

    out = {"deployment": bool(dep.get("spec")), "main": main_c is not None, "launched": serve is not None}
    if main_c is not None:
        env = main_c.get("env", [])
        args = main_c.get("args", [])
        script = " ".join(main_c.get("command", []))
        out.update({
            "tls_rendered": "--ssl-certfile" in script,
            "rust_env": next((e.get("value") for e in env if e.get("name") == "VLLM_USE_RUST_FRONTEND"), None),
            "container_args": args,
            "otel_env": sorted(e["name"] for e in env if e.get("name", "").startswith("OTEL_")),
            "args_otlp": "--otlp-traces-endpoint" in args,
            "args_detailed": "--collect-detailed-traces" in args,
        })
    if serve is not None:
        out.update({
            "serve_args": serve,
            "root_path": "--root-path" in serve,
            "ssl_refresh": "--enable-ssl-refresh" in serve,
            "ssl_certfile": "--ssl-certfile" in serve,
            "serve_otlp": "--otlp-traces-endpoint" in serve,
            "serve_detailed": "--collect-detailed-traces" in serve,
        })
    out["skip_messages"] = [l.strip() for l in log.splitlines() if "[rust-frontend]" in l]
    print(json.dumps(out))

    print()
    if not out["deployment"]:
        print("No workload Deployment was read.")
    elif main_c is None:
        print("The workload Deployment has no main container.")
    else:
        print("Deployment main container:")
        print("  VLLM_USE_RUST_FRONTEND: %s" % ("(unset)" if out["rust_env"] is None else repr(out["rust_env"])))
        print("  TLS arguments rendered into the launch script: %s" % ("yes" if out["tls_rendered"] else "no"))
        print("  container args: %s" % (" ".join(out["container_args"]) or "(none)"))
        print("  OTEL_* env: %s" % (", ".join(out["otel_env"]) or "(none)"))
    print()
    if serve is None:
        print("The stub vllm was not launched (no %s line in the main container log)." % MARK.strip())
    else:
        print("vllm serve received:")
        for tok in serve:
            print("  " + tok)
    print()
    print("Launch script [rust-frontend] messages: %s" % (len(out["skip_messages"]) or "none"))
    for m in out["skip_messages"]:
        print("  " + m)


if __name__ == "__main__":
    main()
