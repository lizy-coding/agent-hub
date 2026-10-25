"""Fixture tests for the generic dispatch lane.

The e2e path runs the real Code Worker handler with a stubbed codex process,
so worktree isolation, frozen scope, validation receipts and integration are
exercised end to end on temporary git repositories.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import unittest
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from agent_hub.agents.backend import AUTO_INTEGRATE, REQUIRE_DECISION, autonomy_gate
from agent_hub.agents.contract import build_worker_request, spec_errors
from agent_hub.gateway.code_worker import CodeWorkerHandler
from agent_hub.graphs.dispatch import MAX_ROUNDS, build_dispatch_graph
from agent_hub.workspace.config import WorkspaceConfig

MARKER = "notes/marker.md"
REPO_FILES = {
    "notes/.gitkeep": "",
    "tests/__init__.py": "",
    "tests/test_stub.py": "import unittest\n\n\nclass StubTest(unittest.TestCase):\n    def test_ok(self) -> None:\n        self.assertTrue(True)\n",
}


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


def _make_repo(root: Path, name: str, files: dict[str, str] | None = None) -> tuple[Path, str]:
    repo = root / name
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "test")
    for relative, content in (files or REPO_FILES).items():
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


def _config(root: Path, writable: list[str], readonly: list[str] = ()) -> WorkspaceConfig:
    repositories = {}
    for name in writable:
        repositories[name] = {"runtime_path": str(root / name), "role": "PRIMARY", "writable": True, "managed": True, "source_type": "LOCAL_PATH"}
    for name in readonly:
        repositories[name] = {"runtime_path": str(root / name), "role": "REFERENCE", "writable": False, "managed": True, "source_type": "LOCAL_PATH"}
    return WorkspaceConfig(
        workspace_root=root,
        allowed_paths=[root],
        registry_path=root / "registry.json",
        registry_storage_path=root / "registry.json",
        runtime={"environment": "LOCAL", "repositories": repositories},
    )


def _task(task_id: str, repositories: list[str], *, goal: str = "generic fixture task", risk: str = "LOW", depends_on: list[str] | None = None, allowed: list[str] | None = None) -> dict[str, object]:
    return {
        "task_id": task_id,
        "goal": goal,
        "repositories": repositories,
        "allowed_paths_by_repository": {repository: list(allowed or ["notes/"]) for repository in repositories},
        "validation_by_repository": {repository: [{"check_id": "python_unittest:tests.test_stub", "cwd": "."}] for repository in repositories},
        "depends_on": depends_on or [],
        "risk": risk,
    }


def _spec(spec_id: str, tasks: list[dict[str, object]]) -> dict[str, object]:
    return {"schema_version": "dispatch-spec.v1", "spec_id": spec_id, "tasks": tasks}


class _FakeCodexPopen:
    """Popen stand-in: simulates one codex run per isolated worktree set."""

    leak = False

    def __init__(self, command: list[str], **_: object) -> None:
        self.command = command
        self.returncode = 0
        for index, value in enumerate(command):
            if value == "--add-dir":
                worktree = Path(command[index + 1])
                marker = worktree / MARKER
                marker.parent.mkdir(parents=True, exist_ok=True)
                # Prompt-derived content: chained tasks on one repository must
                # produce a real second diff against the first integration.
                marker.write_text(f"stub: {command[-1][:120]}\n", encoding="utf-8")
                if _FakeCodexPopen.leak:
                    (worktree / "leak.md").write_text("outside scope\n", encoding="utf-8")

    def communicate(self, timeout: object = None) -> tuple[str, str]:
        return "stub-out", ""


class ContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "alpha").mkdir()
        (self.root / "frozen").mkdir()
        self.config = _config(self.root, ["alpha"], readonly=["frozen"])

    def _errors(self, payload: object) -> list[str]:
        with ExitStack() as stack:
            for target in ("os.walk", "pathlib.Path.glob", "pathlib.Path.rglob"):
                stack.enter_context(patch(target, side_effect=AssertionError("no discovery")))
            return spec_errors(payload, self.config)

    def test_valid_spec_has_no_errors(self) -> None:
        self.assertEqual(self._errors(_spec("s1", [_task("t1", ["alpha"])])), [])

    def test_duplicate_id_dependency_and_cycle_are_reported(self) -> None:
        spec = _spec("s1", [
            _task("t1", ["alpha"], depends_on=["t2"]),
            _task("t2", ["alpha"], depends_on=["t1"]),
            _task("t3", ["alpha"]),
            _task("t3", ["alpha"]),
        ])
        errors = self._errors(spec)
        self.assertIn("DUPLICATE_TASK_ID", errors)
        self.assertTrue(any(error.startswith("DEPENDENCY_CYCLE:") for error in errors))

    def test_unknown_dependency_is_reported(self) -> None:
        errors = self._errors(_spec("s1", [_task("t1", ["alpha"], depends_on=["ghost"])]))
        self.assertIn("UNKNOWN_DEPENDENCY:t1:ghost", errors)

    def test_repository_containment_is_enforced(self) -> None:
        unknown = _spec("s1", [_task("t1", ["nope"])])
        unwritable = _spec("s1", [_task("t1", ["frozen"])])
        escape = _spec("s1", [_task("t1", ["alpha"], allowed=["../escape"])])
        hermes = _spec("s1", [_task("t1", ["alpha"], allowed=[".hermes/cache"])])
        absolute = _spec("s1", [_task("t1", ["alpha"], allowed=["/etc"])])
        self.assertIn("UNKNOWN_REPOSITORY:t1:nope", self._errors(unknown))
        self.assertIn("REPOSITORY_NOT_WRITABLE:t1:frozen", self._errors(unwritable))
        self.assertTrue(any(error.startswith("ALLOWED_PATH_INVALID") for error in self._errors(escape)))
        self.assertTrue(any(error.startswith("ALLOWED_PATH_INVALID") for error in self._errors(hermes)))
        self.assertTrue(any(error.startswith("ALLOWED_PATH_INVALID") for error in self._errors(absolute)))

    def test_validation_contract_is_frozen_against_the_allowlist(self) -> None:
        shell = _spec("s1", [_task("t1", ["alpha"])])
        shell["tasks"][0]["validation_by_repository"]["alpha"] = [{"check_id": "rm -rf /", "cwd": "."}]
        self.assertTrue(any(error.startswith("VALIDATION_CONTRACT:t1:") for error in self._errors(shell)))
        missing = _spec("s1", [_task("t1", ["alpha"])])
        missing["tasks"][0]["validation_by_repository"] = {}
        self.assertIn("REPOSITORY_SCOPE_MISMATCH:t1", self._errors(missing))

    def test_worker_request_matches_executor_contract(self) -> None:
        from agent_hub.agents.contract import DispatchTask

        repo, head = _make_repo(self.root, "alpha")
        task = DispatchTask.model_validate(_task("t1", ["alpha"]))
        request = build_worker_request(task, {"alpha": repo}, {"alpha": head}, timeout_seconds=60)
        self.assertEqual(request["execution_kind"], "generic_task")
        self.assertEqual(request["repositories"][0]["base_revision"], head)
        writable = request["writable_repositories"][0]
        self.assertEqual(writable["allowed_paths"], request["allowed_paths_by_repository"]["alpha"])
        # Normalized check entries keep the receipt comparison exact.
        self.assertEqual(set(request["validation_by_repository"]["alpha"][0]), {"check_id", "cwd", "timeout_seconds"})


class AutonomyGateTest(unittest.TestCase):
    def test_only_opted_in_low_risk_auto_integrates(self) -> None:
        self.assertEqual(autonomy_gate("LOW", True, "auto-low-risk"), AUTO_INTEGRATE)
        self.assertEqual(autonomy_gate("MEDIUM", True, "auto-low-risk"), REQUIRE_DECISION)
        self.assertEqual(autonomy_gate("LOW", True, "review"), REQUIRE_DECISION)
        self.assertEqual(autonomy_gate("LOW", False, "auto-low-risk"), REQUIRE_DECISION)


class _SubprocessProxy:
    """Route only the executor's Popen (codex) to the fake; git stays real."""

    def __init__(self, fake: type) -> None:
        self._fake = fake

    def __getattr__(self, name: str):
        return getattr(subprocess, name)

    def Popen(self, *args: object, **kwargs: object):
        return self._fake(*args, **kwargs)


class DispatchGraphTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.control = self.root / "control"
        self.config = _config(self.root, ["alpha", "beta"])
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), CodeWorkerHandler)
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.graph = build_dispatch_graph(self.config, control_root=self.control)

    def _endpoint(self) -> patch:
        return patch.dict(os.environ, {"AGENT_HUB_CODE_WORKER_ENDPOINT": f"http://127.0.0.1:{self.server.server_port}"})

    def _run_patches(self) -> ExitStack:
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("agent_hub.execution.control.DEFAULT_CONTROL_ROOT", self.control))
        stack.enter_context(patch("agent_hub.execution.decomposition_worker.subprocess", _SubprocessProxy(_FakeCodexPopen)))
        stack.enter_context(self._endpoint())
        return stack

    def _spec(self, tasks: list[dict[str, object]]) -> dict[str, object]:
        return _spec("fixture", tasks)

    def test_plan_only_previews_without_touching_the_worker(self) -> None:
        _make_repo(self.root, "alpha")
        calls = []
        handler = CodeWorkerHandler
        original = handler.do_POST

        def counting(self_handler, *args, **kwargs):
            calls.append(1)
            return original(self_handler, *args, **kwargs)

        with patch.object(handler, "do_POST", counting):
            result = self.graph.invoke({"spec": self._spec([_task("t1", ["alpha"])]), "execute": False})
        self.assertEqual(calls, [])
        self.assertEqual(result["result"]["status"], "PLAN_ONLY")
        self.assertEqual(result["result"]["ready_tasks"], ["t1"])
        program = result["dispatch_program"]
        self.assertEqual(program["status"], "PLAN_ONLY")
        self.assertTrue(program["repository_paths"]["alpha"])

    def test_invalid_spec_is_rejected_without_dispatch(self) -> None:
        cyclic = _spec("fixture", [
            _task("t1", ["alpha"], depends_on=["t2"]),
            _task("t2", ["alpha"], depends_on=["t1"]),
        ])
        result = self.graph.invoke({"spec": cyclic, "execute": True})
        self.assertEqual(result["result"]["status"], "SPEC_INVALID")
        self.assertTrue(any(error.startswith("DEPENDENCY_CYCLE:") for error in result["result"]["errors"]))

    def test_low_risk_auto_integrates_and_medium_risk_parks(self) -> None:
        repo_a, head_a = _make_repo(self.root, "alpha")
        repo_b, head_b = _make_repo(self.root, "beta")
        with self._run_patches():
            result = self.graph.invoke({
                "spec": self._spec([_task("t-alpha", ["alpha"], risk="LOW"), _task("t-beta", ["beta"], risk="MEDIUM")]),
                "execute": True,
                "autonomy": "auto-low-risk",
                "max_concurrent": 2,
            })
        program = result["dispatch_program"]
        by_id = {item["task_id"]: item for item in program["tasks"]}
        self.assertEqual(by_id["t-alpha"]["status"], "DONE")
        self.assertEqual(by_id["t-beta"]["status"], "REVIEW_REQUIRED")
        self.assertEqual(program["status"], "REVIEW_PENDING")
        # The LOW-risk task landed as a real commit in its repository.
        self.assertTrue((repo_a / MARKER).exists())
        self.assertNotEqual(_git(repo_a, "rev-parse", "HEAD"), head_a)
        self.assertIn(f"refactor: t-alpha", _git(repo_a, "log", "--format=%s", "-1"))
        # The MEDIUM-risk task wrote nothing into the user checkout.
        self.assertFalse((repo_b / MARKER).exists())
        self.assertEqual(_git(repo_b, "rev-parse", "HEAD"), head_b)
        # One decision record would appear only after dispatch-decide.
        self.assertEqual(program["human_decisions"], [])

    def test_review_decision_integrates_the_parked_task(self) -> None:
        repo_a, head_a = _make_repo(self.root, "alpha")
        with self._run_patches():
            first = self.graph.invoke({
                "spec": self._spec([_task("t1", ["alpha"], risk="MEDIUM")]),
                "execute": True,
                "autonomy": "review",
            })
            self.assertEqual(first["dispatch_program"]["status"], "REVIEW_PENDING")
            self.assertEqual(_git(repo_a, "rev-parse", "HEAD"), head_a)
            second = self.graph.invoke({
                **first,
                "execute": True,
                "decision": {"decision_id": "t1", "choice": "approve", "reason": "reviewed"},
            })
        program = second["dispatch_program"]
        self.assertEqual(program["tasks"][0]["status"], "DONE")
        self.assertEqual(program["human_decisions"][0]["choice"], "approve")
        self.assertNotEqual(_git(repo_a, "rev-parse", "HEAD"), head_a)
        self.assertTrue((repo_a / MARKER).exists())

    def test_scope_violation_fails_the_task_without_integration(self) -> None:
        repo_a, head_a = _make_repo(self.root, "alpha")
        with self._run_patches():
            _FakeCodexPopen.leak = True
            try:
                result = self.graph.invoke({
                    "spec": self._spec([_task("t1", ["alpha"], risk="LOW")]),
                    "execute": True,
                    "autonomy": "auto-low-risk",
                })
            finally:
                _FakeCodexPopen.leak = False
        task = result["dispatch_program"]["tasks"][0]
        self.assertEqual(task["status"], "FAILED")
        self.assertEqual(task["blocker"], "migration_scope_guard")
        self.assertEqual(_git(repo_a, "rev-parse", "HEAD"), head_a)
        self.assertFalse((repo_a / MARKER).exists())

    def test_dependency_chain_completes_in_order(self) -> None:
        _make_repo(self.root, "alpha")
        with self._run_patches():
            result = self.graph.invoke({
                "spec": self._spec([
                    _task("t1", ["alpha"], risk="LOW", goal="chain step one"),
                    _task("t2", ["alpha"], depends_on=["t1"], risk="LOW", goal="chain step two"),
                ]),
                "execute": True,
                "autonomy": "auto-low-risk",
            })
        program = result["dispatch_program"]
        self.assertEqual(program["status"], "COMPLETE")
        self.assertEqual([item["status"] for item in program["tasks"]], ["DONE", "DONE"])
        # The second task integrated on top of the first task's commit.
        self.assertEqual(len(_git(self.root / "alpha", "log", "--oneline").splitlines()), 3)

    def test_round_limit_stops_the_loop(self) -> None:
        _make_repo(self.root, "alpha")

        class _AlwaysFailPopen(_FakeCodexPopen):
            def __init__(self, command, **kwargs):
                super().__init__(command, **kwargs)
                self.returncode = 1

        with patch("agent_hub.execution.decomposition_worker.subprocess", _SubprocessProxy(_AlwaysFailPopen)), \
                patch("agent_hub.execution.control.DEFAULT_CONTROL_ROOT", self.control), \
                self._endpoint():
            result = self.graph.invoke({
                "spec": self._spec([_task("t1", ["alpha"], risk="LOW")]),
                "execute": True,
                "autonomy": "auto-low-risk",
            })
        self.assertEqual(result["dispatch_program"]["tasks"][0]["status"], "FAILED")
        self.assertLessEqual(result["dispatch_program"]["rounds"], MAX_ROUNDS)


if __name__ == "__main__":
    unittest.main()
