"""PLAN_ONLY-gated dispatch CLI: submit declared DAG specs, watch, decide."""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError

from agent_hub.agents.contract import spec_errors
from agent_hub.gateway.refactor_dashboard import fetch_state
from agent_hub.gateway.refactor_run import _call
from agent_hub.gateway.decomposition import _worker_ready
from agent_hub.workspace.config import WorkspaceConfig

HUB_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENDPOINT = "http://127.0.0.1:8766/execute"


def _config() -> WorkspaceConfig:
    return WorkspaceConfig.from_file(HUB_ROOT / "workspace" / "config.json")


def _assistant(server):
    return next(item["assistant_id"] for item in _call("POST", f"{server.rstrip('/')}/assistants/search", {"limit": 50, "offset": 0}) if item["graph_id"] == "dispatch")


def _thread(server, thread_id):
    try:
        return _call("GET", f"{server.rstrip('/')}/threads/{thread_id}")
    except HTTPError as error:
        if error.code == 404:
            return None
        raise


def _resolve_thread(server, thread_id=None):
    if thread_id:
        thread = _thread(server, thread_id)
        if thread is None:
            return None, "THREAD_NOT_FOUND"
        if (thread.get("metadata") or {}).get("program_type") != "dispatch":
            return None, "WRONG_PROGRAM_TYPE"
        return thread_id, None
    threads = _call("POST", f"{server.rstrip('/')}/threads/search", {"limit": 100, "offset": 0})
    candidates = [thread for thread in threads if (thread.get("metadata") or {}).get("program_type") == "dispatch"]
    if not candidates:
        return None, "NO_DISPATCH_PROGRAM"
    return max(candidates, key=lambda item: item.get("updated_at", ""))["thread_id"], None


def _submit(server, thread_id, payload):
    return _call("POST", f"{server.rstrip('/')}/threads/{thread_id}/runs", {"assistant_id": _assistant(server), "input": payload, "multitask_strategy": "reject"})


def _ensure_worker(endpoint, config) -> tuple[bool, str]:
    if _worker_ready(endpoint):
        return True, ""
    writable = [entry for entry in config.runtime.get("repositories", {}).values() if isinstance(entry, dict) and entry.get("writable")]
    if not writable:
        return False, "no writable runtime repository configured"
    env = os.environ.copy()
    env["AGENT_HUB_CODE_WORKER_PORT"] = endpoint.split(":")[2].split("/")[0]
    env["AGENT_HUB_PRIMARY_REPOSITORY_PATH"] = str(Path(str(writable[0]["runtime_path"])).resolve())
    process = subprocess.Popen([str(HUB_ROOT / ".venv/bin/python"), "-m", "agent_hub.gateway.code_worker"], cwd=HUB_ROOT, env=env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(20):
        if _worker_ready(endpoint):
            return True, ""
        time.sleep(0.25)
    return False, f"failed to start worker pid {process.pid}"


def _preview(spec: dict[str, object]) -> str:
    tasks = [item for item in spec.get("tasks", []) if isinstance(item, dict)]
    ready = [str(item.get("task_id")) for item in tasks if not item.get("depends_on")]
    repositories = sorted({str(repository) for item in tasks for repository in item.get("repositories", [])})
    risks = {risk: sum(1 for item in tasks if item.get("risk") == risk) for risk in ("LOW", "MEDIUM", "HIGH")}
    return (f"Tasks: {len(tasks)} | Ready now: {', '.join(ready) or '—'} | Repositories: {', '.join(repositories) or '—'} | "
            f"Risk LOW/MEDIUM/HIGH: {risks['LOW']}/{risks['MEDIUM']}/{risks['HIGH']}")


def run(server, thread_id=None, spec_path=None, execute=False, autonomy=None, max_concurrent=None, output=print):
    try:
        spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
        errors = spec_errors(spec, _config())
        if errors:
            output("SPEC_INVALID: " + "; ".join(errors))
            return 2
        if not execute:
            output(f"PLAN_ONLY: dispatch spec {spec.get('spec_id', '')} validates; pass --execute to dispatch.\n{_preview(spec)}")
            return 3
        config = _config()
        endpoint = os.environ.get("AGENT_HUB_CODE_WORKER_ENDPOINT", DEFAULT_ENDPOINT)
        ready, detail = _ensure_worker(endpoint, config)
        if not ready:
            output(f"WORKER_UNAVAILABLE: {detail}")
            return 3
        if thread_id:
            thread_id, error = _resolve_thread(server, thread_id)
            if error:
                output(error)
                return 2
        else:
            thread_id = _call("POST", f"{server.rstrip('/')}/threads", {"metadata": {"program_type": "dispatch", "spec_id": str(spec.get("spec_id", ""))}})["thread_id"]
        payload: dict[str, object] = {"spec": spec, "execute": True}
        if autonomy:
            payload["autonomy"] = autonomy
        if max_concurrent:
            payload["max_concurrent"] = max_concurrent
        run_info = _submit(server, thread_id, payload)
        output(f"Spec ID: {spec.get('spec_id', '')}\nThread ID: {thread_id}\nRun ID: {run_info['run_id']}\nEndpoint: {endpoint}\nAutonomy: {autonomy or 'review'}\nStatus: DISPATCH_SUBMITTED")
        return 0
    except (OSError, ValueError, KeyError) as error:
        output(f"DISPATCH_SPEC_ERROR: {error}")
    except (URLError, HTTPError) as error:
        output(f"DISCONNECTED: {error}")
    return 2


def render(state: dict[str, object]) -> str:
    values = state.get("values") or {}
    program = values.get("dispatch_program") if isinstance(values, dict) else None
    if not isinstance(program, dict):
        return "NO_DISPATCH_PROGRAM"
    lines = [
        "Dispatch Program",
        f"Spec ID: {program.get('spec_id', '—')} | Status: {program.get('status', '—')} | Autonomy: {program.get('autonomy', '—')} | Rounds: {program.get('rounds', 0)} | Max concurrent: {program.get('max_concurrent', '—')}",
    ]
    for item in program.get("tasks", []):
        if not isinstance(item, dict):
            continue
        integration = item.get("integration") if isinstance(item.get("integration"), dict) else {}
        commits = ", ".join(f"{name}:{oid[:12]}" for name, oid in (integration.get("commits") or {}).items()) or "—"
        lines.append(
            f"Task: {item.get('task_id', '—')} | risk={item.get('risk', '—')} | status={item.get('status', '—')} | "
            f"issues={'; '.join(item.get('validation_issues', [])) or '—'} | blocker={item.get('blocker', '') or '—'} | commits={commits}"
        )
    for decision in program.get("human_decisions", []):
        if isinstance(decision, dict):
            lines.append(f"Decision: {decision.get('decision_id', '—')} -> {decision.get('choice', '—')} ({decision.get('reason', '')})")
    return "\n".join(lines)


def status(server, thread_id=None, output=print):
    try:
        thread_id, error = _resolve_thread(server, thread_id)
        if error:
            output(error + ("; run ./agent dispatch-run --spec <file>" if error == "NO_DISPATCH_PROGRAM" else ""))
            return 2
        output(render(fetch_state(server, thread_id)))
        return 0
    except (URLError, OSError) as error:
        output(f"DISCONNECTED: {error}")
    except HTTPError as error:
        output("THREAD_NOT_FOUND" if error.code == 404 else f"DISPATCH_ERROR: {error}")
    return 2


def decide(server, thread_id, decision_id, choice, reason="", output=print):
    try:
        if not decision_id or not choice:
            output("DECISION_ERROR: --decision-id and --choice are required")
            return 2
        thread_id, error = _resolve_thread(server, thread_id)
        if error:
            output(error)
            return 2
        run_info = _submit(server, thread_id, {"execute": True, "decision": {"decision_id": decision_id, "choice": choice, "reason": reason, "source": "human"}})
        output(f"Thread ID: {thread_id}\nRun ID: {run_info['run_id']}\nStatus: DECISION_SUBMITTED")
        return 0
    except (URLError, OSError) as error:
        output(f"DISCONNECTED: {error}")
    except Exception as error:
        output(f"DECISION_ERROR: {error}")
    return 2
