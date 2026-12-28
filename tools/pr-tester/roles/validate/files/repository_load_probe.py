"""Probe how a missing model is reported by the model repository load endpoint.

Runs inside a deployed runtime container (any image whose Python can import
kserve), in its own process: the running model server is not touched. It
builds a FastAPI app with the SDK's v2 endpoints and exception handlers, and
drives it in-process through a minimal ASGI call (no network, no httpx).

KServe behavior judged:
  - str() of a ModelMissingError is its path, for a str path and for a
    path-like object (runtimes raise it with pathlib.Path);
  - POST /v2/repository/models/<name>/load for a model whose files are
    missing answers 503 (ModelNotReady), and the error names
    ModelMissingError and the path, never a 500.

Prints one JSON document:
  {python, sdk, import_error?,
   scenarios: [{id, title, expect, result: PASS|FAIL|BLOCKED|SKIP, detail,
                blocked_by?, response?}]}
"""

import asyncio
import json
import os
import pathlib
import sys
import tempfile

MISSING_PATH = "/mnt/models/kserve-pr-tester-missing"
MODEL = "kserve-pr-tester-missing-model"

out = {"python": sys.version.split()[0], "scenarios": []}
try:
    import kserve
    import fastapi
    from kserve.errors import ModelMissingError, ModelNotReady
    from kserve.model_repository import ModelRepository
    from kserve.protocol.dataplane import DataPlane
    from kserve.protocol.model_repository_extension import ModelRepositoryExtension
    from kserve.protocol.rest.v2_endpoints import register_v2_endpoints
except Exception as e:  # noqa: BLE001 - report any import problem
    out["import_error"] = f"{type(e).__name__}: {e}"
    print(json.dumps(out))
    sys.exit(0)
out["sdk"] = os.path.dirname(kserve.__file__)


def scenario(sid, title, expect, ok, detail, **extra):
    out["scenarios"].append(dict(id=sid, title=title, expect=expect,
                                 result="PASS" if ok else "FAIL", detail=detail, **extra))


def str_of(path):
    try:
        return str(ModelMissingError(path)), None
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"


def build_app(repository):
    """FastAPI app with the v2 endpoints and the model server's exception handlers."""
    app = fastapi.FastAPI()
    extension = ModelRepositoryExtension(model_registry=repository)
    register_v2_endpoints(app, DataPlane(model_registry=repository), extension)
    handlers = "RESTServer._add_exception_handlers"
    try:
        from kserve.protocol.rest.server import RESTServer
        RESTServer._add_exception_handlers(None, app)
    except Exception as e:  # noqa: BLE001 - older SDKs: register the two that matter
        from kserve.errors import generic_exception_handler, model_not_ready_handler
        app.add_exception_handler(ModelNotReady, model_not_ready_handler)
        app.add_exception_handler(Exception, generic_exception_handler)
        handlers = f"ModelNotReady + generic handlers ({type(e).__name__}: {e})"
    return app, handlers


async def post(app, path):
    """One POST through the ASGI app; returns (status, body text, raised)."""
    sent = {"status": None, "body": b""}
    received = False

    async def receive():
        nonlocal received
        if received:
            await asyncio.sleep(3600)
        received = True
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            sent["status"] = message["status"]
        elif message["type"] == "http.response.body":
            sent["body"] += message.get("body", b"")

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
             "method": "POST", "scheme": "http", "path": path, "raw_path": path.encode(),
             "root_path": "", "query_string": b"", "headers": [(b"host", b"probe")],
             "client": ("127.0.0.1", 1), "server": ("probe", 80)}
    raised = None
    try:
        await app(scope, receive, send)
    except Exception as e:  # noqa: BLE001 - Starlette re-raises after the 500 is sent
        raised = f"{type(e).__name__}: {e}"
    return sent["status"], sent["body"].decode("utf-8", "replace"), raised


def judge_load(sid, title, status, body, raised, path_text, handlers):
    expect = ("503 (ModelNotReady) whose error names ModelMissingError and the path "
              f"{path_text}, not a 500")
    try:
        error = json.loads(body).get("error", "")
    except Exception:  # noqa: BLE001
        error = body
    missing = [label for label, hit in (
        ("status 503", status == 503),
        ("ModelMissingError in the error", "ModelMissingError" in error),
        (f"path {path_text} in the error", path_text in error),
    ) if not hit]
    detail = (f"HTTP {status}: {error[:300]}"
              + (f"; the app raised {raised}" if raised else "")
              + ("" if not missing else f"; missing: {', '.join(missing)}"))
    scenario(sid, title, expect, not missing, detail,
             response={"status": status, "body": body[:2000], "raised": raised, "handlers": handlers})


class MissingModelRepository(ModelRepository):
    """Load fails the way a runtime does when the model files are absent."""

    def __init__(self, path):
        super().__init__(models_dir=tempfile.mkdtemp(prefix="kserve-pr-tester-"))
        self.path = path

    async def load(self, name):
        raise ModelMissingError(self.path)


async def main():
    # 1-2. str() of the error.
    pathlike = pathlib.PurePosixPath(MISSING_PATH)
    text, err = str_of(pathlike)
    pathlike_ok = text == MISSING_PATH
    scenario("str-pathlike", "str() of a ModelMissingError raised with a path-like object is the path",
             f"str(ModelMissingError(PurePosixPath('{MISSING_PATH}'))) == '{MISSING_PATH}'",
             pathlike_ok, f"raised {err}" if err else f"returned {text!r}")
    text, err = str_of(MISSING_PATH)
    scenario("str-plain", "str() of a ModelMissingError raised with a str path is the path",
             f"str(ModelMissingError('{MISSING_PATH}')) == '{MISSING_PATH}'",
             text == MISSING_PATH, f"raised {err}" if err else f"returned {text!r}")

    load_path = f"/v2/repository/models/{MODEL}/load"

    # 3. Load endpoint, path given as str: the endpoint mapping itself.
    app, handlers = build_app(MissingModelRepository(MISSING_PATH))
    status, body, raised = await post(app, load_path)
    judge_load("http-load-plain", "repository load of a model missing at a str path answers 503",
               status, body, raised, MISSING_PATH, handlers)

    # 4. Load endpoint, path given as pathlib.Path (what the runtimes raise).
    app, handlers = build_app(MissingModelRepository(pathlib.Path(MISSING_PATH)))
    status, body, raised = await post(app, load_path)
    judge_load("http-load-pathlike", "repository load of a model missing at a pathlib.Path answers 503",
               status, body, raised, MISSING_PATH, handlers)

    # 5. The sklearn runtime's own repository, on an empty model directory.
    sid, title = "http-load-sklearn", "sklearn runtime: repository load of an empty model directory answers 503"
    try:
        from sklearnserver.sklearn_model_repository import SKLearnModelRepository
    except Exception as e:  # noqa: BLE001
        out["scenarios"].append(dict(id=sid, title=title, expect="runs where sklearnserver is installed",
                                     result="SKIP", detail=f"not applicable: sklearnserver is not importable here ({type(e).__name__}: {e})"))
    else:
        models_dir = tempfile.mkdtemp(prefix="kserve-pr-tester-sklearn-")
        repository = SKLearnModelRepository(model_dir=models_dir)  # empty: loads nothing
        empty = os.path.join(models_dir, MODEL)
        os.mkdir(empty)
        app, handlers = build_app(repository)
        status, body, raised = await post(app, load_path)
        judge_load(sid, title, status, body, raised, empty, handlers)

    # The load scenarios that use a path-like object share the str() root cause.
    if not pathlike_ok:
        for s in out["scenarios"]:
            if s["id"] in ("http-load-pathlike", "http-load-sklearn") and s["result"] == "FAIL":
                s["result"] = "BLOCKED"
                s["blocked_by"] = "str-pathlike"
                s["detail"] = ("blocked: str() of a ModelMissingError with a path-like object fails "
                               f"(see str-pathlike); observed {s['detail']}")


asyncio.run(main())
print(json.dumps(out))
