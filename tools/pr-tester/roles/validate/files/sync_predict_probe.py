"""Probe the slow synchronous predict warning of kserve.Model.

Runs inside a deployed runtime container (any image whose Python can import
kserve), in its own process: the running model server is not touched. It
subclasses kserve.Model, calls it the way the model server does
(await model(body, headers)) and captures what the kserve logger emits.

Prints one JSON document:
  {python, sdk, import_error?, settings: {supported, error},
   scenarios: [{id, title, expect, result: PASS|FAIL|BLOCKED, detail,
                warnings: [...], response?}]}

Judging stays generic: a warning is any WARNING-or-higher record on the kserve
logger that names the probe model, so the exact wording can change.
"""

import asyncio
import json
import logging
import math
import os
import re
import sys
import time

DELAY = float(os.environ.get("PROBE_DELAY_S", "0.15"))
THRESHOLD_MS = 100.0
BODY = {"instances": [[1.0, 2.0, 3.0, 4.0]]}
SETTINGS = ("sync_predict_warning_threshold_ms", "sync_predict_warning_interval_seconds")

out = {"python": sys.version.split()[0], "scenarios": []}
try:
    import kserve
    from kserve import Model
    from kserve.logging import logger as kserve_logger
except Exception as e:  # noqa: BLE001 - report any import problem
    out["import_error"] = f"{type(e).__name__}: {e}"
    print(json.dumps(out))
    sys.exit(0)
out["sdk"] = os.path.dirname(kserve.__file__)


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.messages = []

    def emit(self, record):
        try:
            self.messages.append(record.getMessage())
        except Exception as e:  # noqa: BLE001
            self.messages.append(f"<unformattable record: {e}>")


capture = Capture()
kserve_logger.addHandler(capture)
if kserve_logger.getEffectiveLevel() > logging.WARNING:
    kserve_logger.setLevel(logging.WARNING)


class SlowModel(Model):
    def __init__(self, name, delay, fail=False, **settings):
        super().__init__(name, **settings)
        self.delay, self.fail, self.ready = delay, fail, True

    def predict(self, payload, headers=None):
        time.sleep(self.delay)
        if self.fail:
            raise RuntimeError("probe predict failure")
        return {"predictions": payload["instances"]}


class AsyncSlowModel(Model):
    def __init__(self, name, delay, **settings):
        super().__init__(name, **settings)
        self.delay, self.ready = delay, True

    async def predict(self, payload, headers=None):
        await asyncio.sleep(self.delay)
        return {"predictions": payload["instances"]}


def warnings_for(name, start):
    return [m for m in capture.messages[start:] if name in m]


async def call(model, times=1):
    """Calls the model like the model server does; returns (responses, error)."""
    responses = []
    for _ in range(times):
        try:
            res = await model(dict(BODY), {})
        except Exception as e:  # noqa: BLE001
            return responses, e
        responses.append(res[0] if isinstance(res, tuple) else res)
    return responses, None


def scenario(sid, title, expect, ok, detail, warnings, **extra):
    out["scenarios"].append(dict(id=sid, title=title, expect=expect,
                                 result="PASS" if ok else "FAIL",
                                 detail=detail, warnings=warnings, **extra))


def blocked(sid, title, expect, why, by):
    out["scenarios"].append(dict(id=sid, title=title, expect=expect,
                                 result="BLOCKED", detail=why, blocked_by=by, warnings=[]))


def count(n):
    return f"{n} warning{'s' if n != 1 else ''}"


async def main():
    # Settings: does the Model constructor take them, and validate them?
    try:
        Model("probe-settings", **{SETTINGS[0]: THRESHOLD_MS, SETTINGS[1]: 60.0})
        out["settings"] = {"supported": True, "error": ""}
    except TypeError as e:
        out["settings"] = {"supported": False, "error": f"TypeError: {e}"}
    supported = out["settings"]["supported"]
    no_settings = ("blocked: the Model constructor does not accept "
                   f"{SETTINGS[0]} / {SETTINGS[1]} (see the settings result)")

    first_ok = False

    # 1. Default settings: two slow inline calls in a row.
    name = "probe-slow-default"
    mark = len(capture.messages)
    responses, err = await call(SlowModel(name, DELAY), times=2)
    w = warnings_for(name, mark)
    expect = (f"a slow ({DELAY * 1000:.0f} ms) inline synchronous predict logs a warning "
              "naming the model, the handler (SlowModel.predict), the elapsed time and "
              f"the {THRESHOLD_MS:.0f} ms threshold")
    if err is not None:
        scenario("slow-default", "slow inline sync predict warns", expect, False,
                 f"the call failed: {type(err).__name__}: {err}", w)
        first_ok = False
    else:
        msg = w[0] if w else ""
        missing = [label for label, hit in (
            ("model name", name in msg),
            ("handler SlowModel.predict", "SlowModel.predict" in msg),
            ("elapsed time in ms", bool(re.search(r"\d+(\.\d+)?\s*ms", msg))),
            ("threshold 100", "100" in msg),
        ) if not hit]
        first_ok = bool(w) and not missing
        scenario("slow-default", "slow inline sync predict warns", expect, first_ok,
                 (f"warned: {msg}" if first_ok else
                  f"warning lacks {', '.join(missing)}: {msg}" if w else
                  f"no warning after {len(responses)} slow calls"), w)
        scenario("result-unchanged", "the warning does not change the prediction",
                 "the response is what predict returned", responses[:1] == [{"predictions": BODY["instances"]}],
                 f"response: {json.dumps(responses[:1])[:300]}", [], response=responses[:1])
        rate_ok = len(w) == 1
        if not w:
            blocked("rate-limited", "warnings are rate-limited per model instance",
                    "the second slow call within the 60 s interval logs no warning",
                    "blocked: the first slow call logged no warning (see slow-default)", "slow-default")
        else:
            scenario("rate-limited", "warnings are rate-limited per model instance",
                     "the second slow call within the 60 s interval logs no warning", rate_ok,
                     f"{count(len(w))} for 2 slow calls", w)

    # 2. Fast inline predict.
    name = "probe-fast"
    mark = len(capture.messages)
    _, err = await call(SlowModel(name, 0.0), times=3)
    w = warnings_for(name, mark)
    scenario("fast", "fast inline sync predict does not warn",
             "no warning for 3 calls well under the threshold",
             err is None and not w,
             f"the call failed: {type(err).__name__}: {err}" if err else f"{count(len(w))} for 3 fast calls", w)

    # 3. Async predict, as slow as the inline one.
    name = "probe-async"
    mark = len(capture.messages)
    _, err = await call(AsyncSlowModel(name, DELAY), times=1)
    w = warnings_for(name, mark)
    scenario("async", "async predict does not warn",
             "no warning: an awaited handler does not hold the event loop",
             err is None and not w,
             f"the call failed: {type(err).__name__}: {err}" if err else f"{count(len(w))} for a {DELAY * 1000:.0f} ms async call", w)

    # 4. Slow predict that raises.
    name = "probe-raises"
    mark = len(capture.messages)
    _, err = await call(SlowModel(name, DELAY, fail=True), times=1)
    w = warnings_for(name, mark)
    raised_ok = isinstance(err, RuntimeError) and str(err) == "probe predict failure"
    if not first_ok and not w:
        blocked("raises", "a slow predict that raises still warns",
                "one warning, and the original exception reaches the caller unchanged",
                "blocked: slow inline predict does not warn at all (see slow-default)"
                + ("" if raised_ok else f"; exception seen: {type(err).__name__}: {err}"), "slow-default")
    else:
        leaked = [label for label, text in (
            ("exception text", "probe predict failure"),
            ("request data", "1.0, 2.0, 3.0, 4.0"),
        ) if any(text in m for m in w)]
        scenario("raises", "a slow predict that raises still warns",
                 "one warning without the exception text or request data, and the "
                 "original exception reaches the caller unchanged",
                 raised_ok and len(w) == 1 and not leaked,
                 f"{count(len(w))}; exception: {type(err).__name__ if err else 'none'}: {err}"
                 + (f"; warning contains the {' and the '.join(leaked)}" if leaked else ""), w)

    # 5. Slow predict offloaded to a worker thread.
    name = "probe-offloaded"
    title = "offloaded sync predict does not warn"
    expect = ("no warning for 2 slow calls with offload_sync_predict=True: "
              "the event loop is not held, and the response is what predict returned")
    try:
        model = SlowModel(name, DELAY, offload_sync_predict=True)
    except TypeError as e:
        out["scenarios"].append(dict(id="offloaded", title=title, expect=expect, result="SKIP",
                                     detail=f"this SDK has no offload_sync_predict ({e})", warnings=[]))
        model = None
    if model is not None:
        mark = len(capture.messages)
        responses, err = await call(model, times=2)
        w = warnings_for(name, mark)
        if not first_ok and not w:
            blocked("offloaded", title, expect,
                    "blocked: slow inline predict does not warn at all, so no warning here "
                    "proves nothing (see slow-default)", "slow-default")
        else:
            scenario("offloaded", title, expect,
                     err is None and not w and responses[:1] == [{"predictions": BODY["instances"]}],
                     f"the call failed: {type(err).__name__}: {err}" if err else
                     f"{count(len(w))} for 2 slow offloaded calls; response: {json.dumps(responses[:1])[:200]}", w)

    # 6-8. Settings.
    if not supported:
        scenario("settings", "Model accepts the warning settings",
                 f"Model(name, {SETTINGS[0]}=..., {SETTINGS[1]}=...) is accepted",
                 False, out["settings"]["error"], [])
        for sid, title, expect in (
            ("threshold-zero", "threshold 0 disables the warning", "no warning for a slow call"),
            ("interval-zero", "interval 0 warns on every slow call", "2 warnings for 2 slow calls"),
            ("invalid-settings", "invalid settings are rejected", "ValueError for -1, NaN and inf"),
        ):
            blocked(sid, title, expect, no_settings, "settings")
        return
    scenario("settings", "Model accepts the warning settings",
             f"Model(name, {SETTINGS[0]}=..., {SETTINGS[1]}=...) is accepted", True, "accepted", [])

    name = "probe-threshold-zero"
    mark = len(capture.messages)
    _, err = await call(SlowModel(name, DELAY, **{SETTINGS[0]: 0}), times=1)
    w = warnings_for(name, mark)
    scenario("threshold-zero", "threshold 0 disables the warning", "no warning for a slow call",
             err is None and not w,
             f"the call failed: {type(err).__name__}: {err}" if err else count(len(w)), w)

    name = "probe-interval-zero"
    mark = len(capture.messages)
    _, err = await call(SlowModel(name, DELAY, **{SETTINGS[1]: 0}), times=2)
    w = warnings_for(name, mark)
    scenario("interval-zero", "interval 0 warns on every slow call", "2 warnings for 2 slow calls",
             err is None and len(w) == 2,
             f"the call failed: {type(err).__name__}: {err}" if err else f"{count(len(w))} for 2 slow calls", w)

    accepted = []
    for setting in SETTINGS:
        for value in (-1.0, math.nan, math.inf):
            try:
                Model("probe-invalid", **{setting: value})
                accepted.append(f"{setting}={value}")
            except ValueError:
                pass
            except Exception as e:  # noqa: BLE001
                accepted.append(f"{setting}={value} ({type(e).__name__})")
    scenario("invalid-settings", "invalid settings are rejected", "ValueError for -1, NaN and inf",
             not accepted, "all rejected with ValueError" if not accepted else "not rejected with ValueError: " + ", ".join(accepted), [])


asyncio.run(main())
print(json.dumps(out))
