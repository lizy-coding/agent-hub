"""Worker backend seam for the dispatch lanes.

The HTTP bridge and the autonomy policy live here so every lane (decomposition
today, the generic dispatch graph) dispatches frozen requests through the same
backend contract instead of owning a private one.
"""
from __future__ import annotations

import json
import os
from urllib.request import Request, urlopen

AUTO_INTEGRATE = "AUTO_INTEGRATE"
REQUIRE_DECISION = "REQUIRE_DECISION"


def dispatch_worker(request: dict[str, object], endpoint: str | None = None) -> dict[str, object]:
    """POST one frozen request to the local Code Worker; errors normalize."""
    endpoint = endpoint or os.environ.get("AGENT_HUB_CODE_WORKER_ENDPOINT")
    if not endpoint:
        return {"status": "WORKER_DISPATCH_FAILED", "reason": "code_worker_endpoint_unconfigured"}
    url = endpoint.rstrip("/") + ("" if endpoint.rstrip("/").endswith("/execute") else "/execute")
    try:
        call = Request(url, data=json.dumps(request).encode(), headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(call, timeout=int(os.environ.get("AGENT_HUB_CODEX_TIMEOUT_SECONDS", "1800")) + 60) as response:
            return json.loads(response.read())
    except TimeoutError as error:
        return {"status": "WORKER_DISPATCH_TIMEOUT", "reason": "code_worker_timeout", "detail": str(error)}
    except (json.JSONDecodeError, ValueError) as error:
        return {"status": "WORKER_DISPATCH_FAILED", "reason": "code_worker_invalid_response", "detail": str(error)}
    except OSError as error:
        return {"status": "WORKER_DISPATCH_FAILED", "reason": "code_worker_unreachable", "detail": str(error)}


def autonomy_gate(risk: str, gates_pass: bool, autonomy: str) -> str:
    """Route one validated task to auto-integration or a human decision.

    Only an explicitly opted-in low-risk mode auto-integrates; the default
    review autonomy parks every task.
    """
    if autonomy == "auto-low-risk" and gates_pass and risk == "LOW":
        return AUTO_INTEGRATE
    return REQUIRE_DECISION
