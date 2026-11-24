#!/usr/bin/env python3
"""Pick the inference logger CloudEvents that belong to one request.

Reads the event sink log on stdin: one JSON object per received event,
{"path", "headers" (lowercased), "body"}. Events of the request are the ones
whose body (raw, or base64-decoded) contains MARKER.

Prints a JSON summary on the first line:
  {"events": N, "request": bool, "response": bool,
   "statuscode": "<ce-statuscode of the response event>" | null,
   "response_body": "<response event body>"}
followed by one readable line per matching event.
"""
import base64
import json
import sys


def decode(body):
    try:
        return base64.b64decode(body, validate=True).decode()
    except Exception:
        return ""


def main():
    marker = sys.argv[1]
    events = []
    for line in sys.stdin:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        body = ev.get("body", "")
        if marker not in body:
            decoded = decode(body)
            if marker not in decoded:
                continue
            body = decoded
        headers = ev.get("headers", {})
        ce_type = headers.get("ce-type", "")
        kind = "response" if "response" in ce_type else "request" if "request" in ce_type else "other"
        events.append({"kind": kind, "headers": headers, "body": body})

    responses = [e for e in events if e["kind"] == "response"]
    summary = {
        "events": len(events),
        "request": any(e["kind"] == "request" for e in events),
        "response": bool(responses),
        "statuscode": responses[0]["headers"].get("ce-statuscode") if responses else None,
        "response_body": responses[0]["body"] if responses else "",
    }
    print(json.dumps(summary))
    if not events:
        print(f"No event carrying {marker} reached the sink.")
    for e in events:
        h = e["headers"]
        print(
            f"{e['kind']:8} ce-type={h.get('ce-type', '-')} ce-id={h.get('ce-id', '-')} "
            f"ce-statuscode={h.get('ce-statuscode', '-')} body={e['body'][:300]}"
        )


if __name__ == "__main__":
    main()
