"""Generic declared-DAG dispatch lane.

Executes a hand-declared DispatchSpec: schedule ready tasks, dispatch them to
the shared Code Worker concurrently (one isolated worktree set per task),
validate results, and either auto-integrate low-risk work under an explicit
opt-in or park it for a human decision.  The spec is the only task source;
this graph never generates tasks and never touches sync-plan state.
"""
from __future__ import annotations

import logging
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from agent_hub.agents.backend import AUTO_INTEGRATE, autonomy_gate, dispatch_worker
from agent_hub.agents.contract import (
    DEFAULT_MAX_CONCURRENT,
    MAX_CONCURRENT_LIMIT,
    SPEC_SCHEMA_VERSION,
    DispatchTask,
    build_worker_request,
    runtime_repositories,
    spec_errors,
)
from agent_hub.execution.control import ControlError, ExecutionStore
from agent_hub.execution.integration import integrate as integrate_verified, validate_result

LOGGER = logging.getLogger(__name__)
MAX_ROUNDS = 8
TERMINAL_FAILED = {"FAILED", "BLOCKED", "REJECTED"}


class State(TypedDict, total=False):
    spec: dict[str, object]
    execute: bool
    autonomy: str
    max_concurrent: int
    worker_endpoint: str
    decision: dict[str, object]
    dispatch_program: dict[str, object]
    worker_results: dict[str, dict[str, object]]
    integration_results: list[dict[str, object]]
    result: dict[str, object]


def _head_revision(root: Path) -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


def _task(program: dict[str, object], task_id: object) -> dict[str, object] | None:
    for item in program.get("tasks", []):
        if isinstance(item, dict) and item.get("task_id") == task_id:
            return item
    return None


def _summary(program: dict[str, object]) -> dict[str, object]:
    tasks = [item for item in program.get("tasks", []) if isinstance(item, dict)]
    return {
        "status": program.get("status"),
        "spec_id": program.get("spec_id"),
        "rounds": program.get("rounds", 0),
        "autonomy": program.get("autonomy"),
        "tasks": [
            {
                "task_id": item.get("task_id"),
                "risk": item.get("risk"),
                "status": item.get("status"),
                "issues": item.get("validation_issues", []),
                "blocker": item.get("blocker", ""),
                "commits": (item.get("integration") or {}).get("commits", {}) if isinstance(item.get("integration"), dict) else {},
            }
            for item in tasks
        ],
    }


def build_dispatch_graph(config, control_root: Path | None = None):
    store = ExecutionStore(control_root)
    graph = StateGraph(State)

    def freeze(state: State):
        errors = spec_errors(state.get("spec"), config)
        if errors:
            return {"result": {"status": "SPEC_INVALID", "errors": errors}}
        repositories = runtime_repositories(config)
        tasks = [{**item, "status": "PLANNED"} for item in state["spec"]["tasks"]]
        program: dict[str, object] = {
            "schema_version": SPEC_SCHEMA_VERSION,
            "spec_id": str(state["spec"].get("spec_id", "")),
            "autonomy": state.get("autonomy") or "review",
            "max_concurrent": max(1, min(int(state.get("max_concurrent") or DEFAULT_MAX_CONCURRENT), MAX_CONCURRENT_LIMIT)),
            "repository_paths": {name: str(entry["path"]) for name, entry in repositories.items()},
            "tasks": tasks,
            "human_decisions": [],
            "rounds": 0,
        }
        ready_now = [task["task_id"] for task in tasks if not task["depends_on"]]
        if not state.get("execute"):
            program["status"] = "PLAN_ONLY"
            return {"dispatch_program": program, "result": {"status": "PLAN_ONLY", "ready_tasks": ready_now, "task_count": len(tasks)}}
        program["status"] = "SCHEDULING"
        return {"dispatch_program": program, "result": {}}

    def schedule(state: State):
        program = state["dispatch_program"]
        tasks = [item for item in program.get("tasks", []) if isinstance(item, dict)]
        done = {item["task_id"] for item in tasks if item.get("status") == "DONE"}
        for item in tasks:
            if item.get("status") == "PLANNED" and any(dependency in TERMINAL_FAILED for dependency in item.get("depends_on", [])):
                item["status"] = "BLOCKED"
                item["blocker"] = "dependency_failed"
        batch = [
            item
            for item in tasks
            if item.get("status") == "PLANNED"
            and set(item.get("depends_on", [])).issubset(done)
        ][: int(program.get("max_concurrent", DEFAULT_MAX_CONCURRENT))]
        if not batch:
            if all(item.get("status") == "DONE" for item in tasks):
                program["status"] = "COMPLETE"
            elif any(item.get("status") == "REVIEW_REQUIRED" for item in tasks):
                program["status"] = "REVIEW_PENDING"
            elif program.get("rounds", 0) >= MAX_ROUNDS:
                program["status"] = "ROUND_LIMIT_REACHED"
            else:
                program["status"] = "BLOCKED"
            return {"dispatch_program": program, "result": _summary(program)}
        for item in batch:
            item["status"] = "SCHEDULED"
        program["rounds"] = int(program.get("rounds", 0)) + 1
        program["status"] = "DISPATCHING"
        return {"dispatch_program": program, "result": {}}

    def dispatch(state: State):
        program = state["dispatch_program"]
        batch = [item for item in program.get("tasks", []) if isinstance(item, dict) and item.get("status") == "SCHEDULED"]
        if not batch:
            return {}
        endpoint = state.get("worker_endpoint")

        def run_one(task: dict[str, object]):
            try:
                # Base revisions freeze at dispatch time (not spec time) so a
                # same-repository chain integrates against the previous task's
                # committed head, mirroring decomposition's sync_base semantics.
                base_revisions = {name: _head_revision(Path(program["repository_paths"][name])) for name in task["repositories"]}
                request = build_worker_request(
                    DispatchTask.model_validate({key: value for key, value in task.items() if key in DispatchTask.model_fields}),
                    {name: Path(path) for name, path in program["repository_paths"].items()},
                    base_revisions,
                    int(os.environ.get("AGENT_HUB_CODEX_TIMEOUT_SECONDS", "1800")),
                )
                try:
                    frozen = store.reserve(request, task.get("execution_request"))
                except ControlError as error:
                    return task["task_id"], None, {"status": "WORKER_CONTROL_REJECTED", "task_id": task["task_id"], "reason": str(error)}
                LOGGER.info("DISPATCH_WORKER task_id=%s attempt=%s", task["task_id"], frozen.get("attempt_id"))
                return task["task_id"], frozen, dispatch_worker(frozen, endpoint)
            except Exception as error:  # a node exception would strand the SCHEDULED checkpoint
                LOGGER.exception("DISPATCH_RUN_ONE_FAILED task_id=%s", task.get("task_id"))
                return task["task_id"], None, {"status": "WORKER_DISPATCH_FAILED", "task_id": task["task_id"], "reason": "dispatch_bridge_exception", "detail": str(error)}

        with ThreadPoolExecutor(max_workers=int(program.get("max_concurrent", DEFAULT_MAX_CONCURRENT))) as pool:
            outcomes = list(pool.map(run_one, batch))
        results = dict(state.get("worker_results") or {})
        for task_id, frozen, outcome in outcomes:
            task = _task(program, task_id)
            if task is not None and frozen is not None:
                task["execution_request"] = frozen
            results[str(task_id)] = outcome
        return {"dispatch_program": program, "worker_results": results}

    def evaluate(state: State):
        program = state["dispatch_program"]
        results = state.get("worker_results") or {}
        for task in [item for item in program.get("tasks", []) if isinstance(item, dict) and item.get("status") == "SCHEDULED"]:
            outcome = results.get(str(task["task_id"]))
            if not isinstance(outcome, dict):
                task["status"] = "FAILED"
                task["blocker"] = "worker_result_missing"
                continue
            task["worker_result_summary"] = {
                "status": outcome.get("status"),
                "reason": outcome.get("reason", ""),
                "worker_execution_id": outcome.get("worker_execution_id", ""),
                "changed_files": sorted(
                    path
                    for repository in (outcome.get("repositories") or {}).values()
                    if isinstance(repository, dict)
                    for path in repository.get("changed_files", [])
                ),
            }
            if outcome.get("status") != "SUCCESS":
                task["status"] = "FAILED"
                task["blocker"] = str(outcome.get("reason") or outcome.get("status"))
                continue
            request = task.get("execution_request")
            issues = validate_result(store, request, outcome) if isinstance(request, dict) else ["EXECUTION_CONTRACT_MISSING"]
            task["validation_issues"] = issues
            task["status"] = "VALIDATED" if not issues else "FAILED"
            if task["status"] == "FAILED":
                task["blocker"] = ";".join(issues)
        program["status"] = "EVALUATED"
        return {"dispatch_program": program}

    def integrate_task(program: dict[str, object], task: dict[str, object], outcome: dict[str, object]) -> dict[str, object]:
        roots = {name: Path(path) for name, path in program["repository_paths"].items() if name in task["repositories"]}
        return integrate_verified(store, task["execution_request"], outcome, roots)

    def gate(state: State):
        program = state["dispatch_program"]
        results = state.get("worker_results") or {}
        integration_results = list(state.get("integration_results") or [])
        for task in [item for item in program.get("tasks", []) if isinstance(item, dict) and item.get("status") == "VALIDATED"]:
            outcome = results.get(str(task["task_id"])) or {}
            if autonomy_gate(str(task.get("risk")), True, str(program.get("autonomy"))) == AUTO_INTEGRATE:
                try:
                    result = integrate_task(program, task, outcome)
                    task["status"] = "DONE"
                    task["integration"] = {"status": "COMMITTED", "commits": result.get("commits", {})}
                    integration_results.append({"task_id": task["task_id"], "status": "COMMITTED", "commits": result.get("commits", {})})
                except ControlError as error:
                    task["status"] = "BLOCKED"
                    task["blocker"] = f"INTEGRATION_FAILED:{error}"
            else:
                task["status"] = "REVIEW_REQUIRED"
        program["status"] = "REVIEW_PENDING" if any(item.get("status") == "REVIEW_REQUIRED" for item in program["tasks"] if isinstance(item, dict)) else "RUNNING"
        # Worker results stay in state: a decision run re-integrates from them.
        return {"dispatch_program": program, "integration_results": integration_results}

    def apply_decision(state: State):
        program = state["dispatch_program"]
        decision = state.get("decision") or {}
        task = _task(program, decision.get("decision_id"))
        if task is None or task.get("status") != "REVIEW_REQUIRED":
            return {"result": {"status": "DECISION_INVALID", "detail": "decision target is not awaiting review"}}
        choice = str(decision.get("choice", ""))
        record = {"decision_id": decision.get("decision_id"), "choice": choice, "reason": str(decision.get("reason", "")), "source": "human"}
        program.setdefault("human_decisions", []).append(record)
        results = state.get("worker_results") or {}
        outcome = results.get(str(task["task_id"])) or {}
        if choice == "approve":
            try:
                result = integrate_task(program, task, outcome)
                task["status"] = "DONE"
                task["integration"] = {"status": "COMMITTED", "commits": result.get("commits", {})}
            except ControlError as error:
                task["status"] = "BLOCKED"
                task["blocker"] = f"INTEGRATION_FAILED:{error}"
        elif choice == "reject":
            task["status"] = "REJECTED"
        else:
            task["status"] = "REVIEW_REQUIRED"
            program["human_decisions"].pop()
            return {"result": {"status": "DECISION_INVALID", "detail": "choice must be approve or reject"}}
        return {"dispatch_program": program, "decision": {}}

    def reconcile(state: State):
        return {}

    def route_after_reconcile(state: State):
        program = state.get("dispatch_program")
        if isinstance(program, dict) and program.get("schema_version") == SPEC_SCHEMA_VERSION:
            decision = state.get("decision")
            if isinstance(decision, dict) and decision.get("choice"):
                return "apply_decision"
            return "schedule"
        return "freeze"

    def route_after_freeze(state: State):
        if (state.get("result") or {}).get("status") in {"SPEC_INVALID", "PLAN_ONLY"}:
            return END
        return "schedule"

    def route_after_schedule(state: State):
        return "dispatch" if state["dispatch_program"].get("status") == "DISPATCHING" else END

    def route_after_gate(state: State):
        program = state["dispatch_program"]
        if program.get("status") == "REVIEW_PENDING":
            return END
        return "schedule"

    def route_after_decision(state: State):
        if (state.get("result") or {}).get("status") == "DECISION_INVALID":
            return END
        return "schedule"

    graph.add_node("reconcile", reconcile)
    graph.add_node("freeze", freeze)
    graph.add_node("schedule", schedule)
    graph.add_node("dispatch", dispatch)
    graph.add_node("evaluate", evaluate)
    graph.add_node("gate", gate)
    graph.add_node("apply_decision", apply_decision)
    graph.add_edge(START, "reconcile")
    graph.add_conditional_edges("reconcile", route_after_reconcile, {"freeze": "freeze", "schedule": "schedule", "apply_decision": "apply_decision"})
    graph.add_conditional_edges("freeze", route_after_freeze, {"schedule": "schedule", END: END})
    graph.add_conditional_edges("schedule", route_after_schedule, {"dispatch": "dispatch", END: END})
    graph.add_edge("dispatch", "evaluate")
    graph.add_edge("evaluate", "gate")
    graph.add_conditional_edges("gate", route_after_gate, {"schedule": "schedule", END: END})
    graph.add_conditional_edges("apply_decision", route_after_decision, {"schedule": "schedule", END: END})
    return graph.compile()
