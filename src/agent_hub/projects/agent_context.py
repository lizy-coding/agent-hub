"""Refresh managed agent context through explicit LangGraph file intakes."""
from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import yaml

from agent_hub.context.resolver import AGENT_RULE_NAMES, ancestor_agent_rules, terms
from agent_hub.graphs.capability_analysis import build_capability_analysis_graph
from agent_hub.graphs.context_analysis import build_context_analysis_graph
from agent_hub.projects.decomposition_config import AGENT_HUB_ROOT, DEFAULT_REGISTRY, load_decomposition_project
from agent_hub.schemas.models import DevelopmentUnit, Repository, Workspace
from agent_hub.workspace.config import WorkspaceConfig

DEFAULT_OUTPUT = AGENT_HUB_ROOT / "workspace" / "agent-context.json"
TEXT_SUFFIXES = {".dart", ".md", ".yaml", ".yml", ".json", ".js", ".ts", ".toml", ".py", ".sh", ".kts", ".gradle", ".xml", ".kt", ".java", ".cpp", ".cc", ".c", ".h", ".hpp", ".mm", ".m", ".swift", ".cmake", ".txt", ".ini", ".properties", ".iss", ".html", ".css", ".svg", ".lock", ".sql", ".bat", ".ps1", ".rst"}
TEXT_NAMES = {"LICENSE", "NOTICE", "Makefile", ".gitignore", ".gitattributes", ".metadata"}


def _within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _validate_output(output: Path, registry_path: Path, payload: dict) -> None:
    """Reject writes to any managed repository before observing sources."""
    protected = {registry_path.resolve()}
    repositories = []
    for entry in payload.get("projects", {}).values():
        if not isinstance(entry, dict):
            continue
        configured = Path(str(entry.get("workspace_config", "")))
        configured = configured if configured.is_absolute() else AGENT_HUB_ROOT / configured
        protected.add(configured.resolve())
        try:
            config = WorkspaceConfig.from_file(configured)
        except (OSError, ValueError):
            # Invalid registrations block their project; valid projects can still diagnose.
            continue
        protected.update(path.resolve() for path in (config.registry_path, config.registry_storage_path) if path is not None)
        runtime = config.runtime.get("repositories", {})
        if not isinstance(runtime, dict):
            continue
        for repository in runtime.values():
            if isinstance(repository, dict) and repository.get("runtime_path"):
                repositories.append(Path(str(repository["runtime_path"])).resolve())
    if output in protected or any(_within(output, repository) for repository in repositories):
        raise ValueError("agent context output must not overwrite a managed repository or registry/configuration")
    if _within(output, AGENT_HUB_ROOT):
        relative = output.relative_to(AGENT_HUB_ROOT)
        if relative.parts and relative.parts[0] in {"src", "tests", "scripts", ".git", ".agents", ".codex", ".decomposition", ".integration", ".agent-hub", ".execution"}:
            raise ValueError("agent context output must be an artifact, not Hub implementation or control data")
        if relative.as_posix() in {"agent", "AGENTS.md", "CONTEXT.md", "README.md", "README.en.md", "pyproject.toml", "langgraph.json"}:
            raise ValueError("agent context output must not overwrite Hub entrypoints")
    if output.exists() and not output.is_file():
        raise ValueError("agent context output must be a file")


def _write_snapshot(output: Path, snapshot: dict) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, prefix=".agent-context-", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(snapshot, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _git_path(value) -> str | None:
    if value is None:
        return "."
    if not isinstance(value, str) or "\0" in value:
        return None
    normalized = posixpath.normpath(value.replace("\\", "/"))
    if normalized.startswith("/") or normalized == ".." or normalized.startswith("../"):
        return None
    return normalized


def _path_words(value: str) -> set[str]:
    expanded = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    return {word.lower() for word in re.findall(r"[A-Za-z0-9]+", expanded)}


def _path_score(value: str, query: list[str]) -> int:
    words = _path_words(value)
    basename = _path_words(Path(value).stem)
    return sum(3 if term in basename else 1 for term in query if term in words)


def _references(root: Path, value: str, text: str, package_roots: dict[str, Path], *, max_candidates: int | None = None, known_paths: set[str] | None = None) -> list[str]:
    """Follow literal declarations in already captured text, never walk."""
    found = []
    base = (root / value).parent

    def admit(raw: str, directory: Path):
        if max_candidates is not None and len(found) >= max_candidates:
            return
        if not raw or "$" in raw or "*" in raw or raw.startswith(("dart:", "http:", "https:")):
            return
        if raw.startswith("package:"):
            name, _, relative = raw[8:].partition("/")
            if name not in package_roots:
                return
            target = package_roots[name] / "lib" / relative
        else:
            target = directory / raw
        resolved = target.resolve()
        if _within(resolved, root):
            relative = resolved.relative_to(root).as_posix()
            if relative not in (known_paths or set()) and _candidate_reason(root, relative) is None and relative not in found:
                found.append(relative)

    for raw in re.findall(r"(?:import|export)\s+['\"]([^'\"]+)['\"]", text):
        admit(raw, base)
    for raw in re.findall(r"require\(['\"]([^'\"]+)['\"]\)", text):
        if raw.startswith('.'):
            admit(raw if Path(raw).suffix else raw + '.js', base)
    for raw in re.findall(r"`([^`\n]+)`", text):
        if len(raw.split()) == 1 and Path(raw).suffix in TEXT_SUFFIXES:
            admit(raw, root if raw.startswith(('lib/', 'apps/', 'packages/', 'tool/', 'scripts/', 'example/', '.github/')) else base)
    if Path(value).suffix in {'.yml', '.yaml'}:
        try:
            workflow = yaml.safe_load(text)
        except yaml.YAMLError:
            workflow = None
        jobs = workflow.get('jobs', {}) if isinstance(workflow, dict) else {}
        for job in jobs.values() if isinstance(jobs, dict) else []:
            for step in job.get('steps', []) if isinstance(job, dict) else []:
                if not isinstance(step, dict):
                    continue
                directory = root / str(step.get('working-directory', '.'))
                for raw in re.findall(r"[A-Za-z0-9_.\-/]+\.(?:sh|iss|py|dart|js|json|ya?ml)\b", str(step.get('run', ''))):
                    admit(raw, directory)
    return found


def _git(root: Path, *args: str) -> tuple[str, str | None]:
    result = subprocess.run(["git", "--literal-pathspecs", "-C", str(root), *args], capture_output=True, text=True, timeout=20, check=False)
    return result.stdout, None if result.returncode == 0 else result.stderr.strip() or f"git exited {result.returncode}"


def _names(output: str) -> list[str]:
    return list(dict.fromkeys(value.strip("\n") for value in output.split("\0") if value.strip("\n")))


def _candidate_reason(root: Path, value: str) -> str | None:
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts or any(character in value for character in ("\n", "\r", "\0")):
        return "OUTSIDE_REPOSITORY_OR_INVALID_PATH"
    path = root / relative
    try:
        if path.is_symlink() or any(parent.is_symlink() for parent in path.parents if parent == root or root in parent.parents):
            return "SYMLINK"
        resolved = path.resolve()
        if root not in resolved.parents:
            return "OUTSIDE_REPOSITORY"
        if not resolved.exists():
            return "MISSING_OR_DELETED"
        if not resolved.is_file():
            return "DIRECTORY_OR_NONREGULAR_FILE"
    except OSError:
        return "PATH_METADATA_UNREADABLE"
    if resolved.suffix.lower() not in TEXT_SUFFIXES and resolved.name not in TEXT_NAMES:
        return "UNSUPPORTED_TEXT_FORMAT"
    return None


def _workspace_config(entry: dict) -> WorkspaceConfig:
    path = Path(str(entry.get("workspace_config", "")))
    if not path.is_absolute():
        path = AGENT_HUB_ROOT / path
    return WorkspaceConfig.from_file(path)


def _manifest_facts(texts: dict[str, str], primary_manifest: str = "pubspec.yaml") -> tuple[str | None, str | None, list[dict], list[str]]:
    """Bind consumer declarations to selected lockfiles, never sibling HEADs."""
    from agent_hub.projects.inventory import manifest_versions
    versions = manifest_versions(texts, primary_manifest)
    version, version_path = versions["version"], versions["version_source"]
    manifests, lockfiles, gaps = {}, {}, list(versions["unknowns"])
    for value, text in texts.items():
        name = Path(value).name
        if name not in {"pubspec.yaml", "pubspec.lock"}:
            continue
        try:
            payload = yaml.safe_load(text)
        except yaml.YAMLError:
            gaps.append(f"MANIFEST_UNREADABLE: {value}")
            continue
        if not isinstance(payload, dict):
            gaps.append(f"MANIFEST_NOT_A_MAPPING: {value}")
            continue
        if name == "pubspec.lock":
            if not isinstance(payload.get("packages", {}), dict):
                gaps.append(f"LOCK_PACKAGES_NOT_A_MAPPING: {value}")
                continue
            lockfiles[value] = payload
        else:
            manifests[value] = payload
    pins = []
    for manifest_path, manifest in manifests.items():
        for section in ("dependencies", "dev_dependencies", "dependency_overrides"):
            dependencies = manifest.get(section)
            if not isinstance(dependencies, dict):
                continue
            for package, spec in dependencies.items():
                if not isinstance(spec, dict) or "git" not in spec:
                    continue
                git = spec["git"]
                git = git if isinstance(git, dict) else {"url": git}
                requested = git.get("ref")
                matching_locks = []
                for lock_path, lock in lockfiles.items():
                    # A package uses its own lockfile or a selected workspace
                    # ancestor lockfile. An unrelated app lock is not evidence.
                    parent = Path(lock_path).parent
                    consumer_parent = Path(manifest_path).parent
                    if parent != consumer_parent and parent not in consumer_parent.parents:
                        continue
                    locked = (lock.get("packages") or {}).get(package)
                    if isinstance(locked, dict) and locked.get("source") == "git":
                        matching_locks.append((len(parent.parts), lock_path, locked))
                selected_lock = max(matching_locks, key=lambda item: item[0]) if matching_locks else None
                lock_path = selected_lock[1] if selected_lock else None
                locked = selected_lock[2] if selected_lock else {}
                description = locked.get("description") or {}
                description = description if isinstance(description, dict) else {}
                resolved = description.get("resolved-ref")
                declared_path, locked_path = _git_path(git.get("path")), _git_path(description.get("path"))
                lock_matches = description.get("url") in (None, git.get("url")) and description.get("ref") in (None, requested) and declared_path is not None and declared_path == locked_path
                state = "DECLARED_AND_LOCKED" if resolved and lock_matches else "MANIFEST_LOCK_REF_MISMATCH" if selected_lock and not lock_matches else "DECLARED_ONLY"
                if state != "DECLARED_AND_LOCKED":
                    gaps.append(f"{state}: {package} in {manifest_path}")
                pins.append({"package": str(package), "consumer_manifest": manifest_path, "section": section, "url": git.get("url"), "requested_ref": requested, "git_path": declared_path, "locked_git_path": locked_path, "resolved_ref": resolved, "lockfile": lock_path, "locked_version": locked.get("version"), "binding_state": state})
    return version, version_path, pins, gaps


def _target_repository(config: WorkspaceConfig, root: Path, repo_id: str) -> tuple[Repository, str, list[str]]:
    """Load one cached identity; the fallback checks a fixed pubspec only."""
    gaps = []
    storage = config.registry_storage_path
    repository = None
    if storage and storage.is_file():
        try:
            payload = json.loads(storage.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("repositories", []), list):
                raise ValueError("registry cache must contain a repositories list")
            raw = next((item for item in payload.get("repositories", []) if isinstance(item, dict) and item.get("repo_id") == repo_id), None)
            if raw is not None:
                repository = Repository.model_validate(raw)
        except (OSError, ValueError, TypeError) as error:
            gaps.append(f"REGISTRY_CACHE_UNREADABLE: {error}")
    if repository is None:
        gaps.append("TARGET_REGISTRY_METADATA_MISSING: using one explicit root unit")
        manifest = root / "pubspec.yaml"
        has_manifest = manifest.is_file() and not manifest.is_symlink()
        if not has_manifest:
            gaps.append("ROOT_PUBSPEC_MISSING: fallback unit has no manifest evidence")
        unit = DevelopmentUnit(unit_id=f"{repo_id}:.", repo_id=repo_id, relative_path=".", unit_type="library/package" if has_manifest else "unknown", manifests=["pubspec.yaml"] if has_manifest else [], freshness="bounded_fallback")
        return Repository(repo_id=repo_id, path=root, git_root=root, development_units=[unit], freshness="bounded_fallback"), "EXPLICIT_ROOT_FALLBACK", gaps
    old_root = repository.path.resolve()

    def local(value: str) -> str:
        path = (config.workspace_root / value).resolve()
        return path.relative_to(old_root).as_posix() if path == old_root or old_root in path.parents else value

    repository.path = root
    repository.git_root = root
    for item in [repository, *repository.development_units]:
        item.manifests = [local(value) for value in item.manifests]
        for rule in item.rule_files:
            rule.path, rule.scope = local(rule.path), local(rule.scope)
        for validation in item.validation:
            if validation.working_directory:
                validation.working_directory = local(validation.working_directory)
        for evidence in item.evidence:
            evidence.path = local(evidence.path)
        for edge in item.dependencies + item.dependents:
            edge.evidence.path = local(edge.evidence.path)
    if not repository.development_units:
        repository.development_units = [DevelopmentUnit(unit_id=f"{repo_id}:.", repo_id=repo_id, relative_path=".", unit_type="unknown", freshness="bounded_fallback")]
        gaps.append("TARGET_UNITS_MISSING: using one explicit root unit")
    return repository, "CACHED_TARGET_METADATA", gaps


def _refresh_project(project_id: str, entry: dict, registry_path: Path, max_files: int, protected_outputs: set[Path], requirement: str | None = None, *, intake_profile: dict | None = None, project_facts=None, project_config=None, workspace_config=None) -> dict:
    project = project_config or load_decomposition_project(project_id, registry_path=registry_path)
    root = project.repository_paths[project.primary_repository_id].resolve()
    config = workspace_config or _workspace_config(entry)
    protected_outputs.update(path.resolve() for path in (config.registry_path, config.registry_storage_path) if path is not None)
    spec = entry.get("agent_context") or {}
    required = list(dict.fromkeys([project.primary_manifest, *intake_profile.get("required_files", [])])) if intake_profile is not None else []
    if intake_profile is not None:
        normalized_required = []
        for value in required:
            active = ancestor_agent_rules(root, root / value) if Path(value).name in AGENT_RULE_NAMES else []
            replacement = next((rule.relative_to(root).as_posix() for rule in active if rule.parent == (root / value).parent), value)
            normalized_required.append(replacement)
        required = list(dict.fromkeys(normalized_required))
    seeds = list(dict.fromkeys([*required, *(intake_profile.get("candidate_paths", []) if intake_profile is not None else spec.get("seed_files", []))]))
    prefixes = [str(value).rstrip("/") for value in spec.get("change_prefixes", [])]
    unknowns = []
    git_results = {}
    commands = {
        "source_sha": ("rev-parse", "HEAD"),
        "branch": ("rev-parse", "--abbrev-ref", "HEAD"),
        "recent_paths": ("log", "-6", "--format=", "--name-only", "-z", "--no-renames"),
        "worktree_paths": ("diff", "--name-only", "-z", "--no-renames"),
        "index_paths": ("diff", "--cached", "--name-only", "-z", "--no-renames"),
    }
    for key, args in commands.items():
        try:
            output, error = _git(root, *args)
        except (OSError, subprocess.TimeoutExpired) as error:
            output, error = "", str(error)
        git_results[key] = output
        if error:
            unknowns.append(f"GIT_{key.upper()}_UNAVAILABLE: {error}")
    if intake_profile is not None and not any(rule.parent == root for rule in ancestor_agent_rules(root, root / project.primary_manifest)):
        return {'project_id': project_id, 'repository_id': project.primary_repository_id,
                'repository_root': str(root), 'status': 'CONTEXT_REFRESH_FAILED', 'version': None,
                'source_sha': git_results['source_sha'].strip() or None, 'source_snapshot_id': None,
                'branch': git_results['branch'].strip() or None,
                'workspace_dirty_paths': sorted(set(_names(git_results['worktree_paths']) + _names(git_results['index_paths']))),
                'required_files': required, 'selected_files': [], 'unknowns': [*unknowns, 'REQUIRED_ROOT_GUIDE_NOT_OBSERVED'],
                'project_facts': {}, 'acceptance': False, 'metrics': {'inspected_files': 0, 'selected_files': 0, 'max_files': max_files, 'no_walk': True}}
    recent = _names(git_results["recent_paths"])
    worktree = _names(git_results["worktree_paths"])
    index = _names(git_results["index_paths"])
    dirty = sorted(set(worktree + index))
    origins: dict[str, list[str]] = {value: ["required" if value in required else "seed"] for value in seeds}
    ignored = []
    for origin, values in (("dirty_worktree", worktree), ("dirty_index", index), ("recent_commit", recent)):
        for value in values:
            if value not in origins and not any(value == prefix or value.startswith(prefix + "/") for prefix in prefixes):
                ignored.append({"path": value, "reason": "OUTSIDE_MONITORED_CHANGE_PREFIXES", "origin": origin})
                continue
            sources = origins.setdefault(value, [])
            if origin not in sources:
                sources.append(origin)
    query = terms(requirement) if requirement else []
    if requirement:
        names, error = _git(root, "ls-files", "-z")
        if error:
            unknowns.append(f"GIT_PATH_INDEX_UNAVAILABLE: {error}")
        else:
            indexed = [value for value in _names(names) if _path_score(value, query) > 0]
            if intake_profile is not None:
                indexed.sort(key=lambda value: (-_path_score(value, query), value))
                available = max(0, max_files * 4 - len(origins))
                if len(indexed) > available:
                    unknowns.append('CANDIDATE_PROBE_BUDGET_EXHAUSTED: query metadata')
                indexed = indexed[:available]
            for value in indexed:
                if intake_profile is not None or _candidate_reason(root, value) is None:
                    origins.setdefault(value, []).append("query_path_metadata")
    probe_limit = max_files * 4 if intake_profile is not None else None
    if probe_limit is not None and len(origins) > probe_limit:
        unknowns.append(f'CANDIDATE_PROBE_BUDGET_EXHAUSTED: {len(origins) - probe_limit}')
        origins = dict(list(origins.items())[:probe_limit])
    candidates = {}
    retired = []
    for value, origin in origins.items():
        reason = _candidate_reason(root, value)
        if reason:
            if intake_profile is not None and reason == 'MISSING_OR_DELETED' and origin == ['recent_commit']:
                # Only a historical optional input can retire. Explicit seeds,
                # required files and dirty paths never silently downgrade.
                head, head_error = _git(root, 'cat-file', '-e', f'HEAD:{value}')
                deletion, deletion_error = _git(root, 'log', '-1', '--diff-filter=D', '--format=%H', '--', value)
                if head_error and not deletion_error and re.fullmatch(r'[0-9a-f]{40}', deletion.strip()):
                    retired.append({'path': value, 'reason': 'HISTORICAL_INPUT_DELETED', 'deletion_commit': deletion.strip(), 'origins': origin})
                    continue
            ignored.append({"path": value, "reason": reason, "origins": origin})
            if reason != "UNSUPPORTED_TEXT_FORMAT": unknowns.append(f"{reason}: {value}")
            continue
        active = ancestor_agent_rules(root, root / value)
        if Path(value).name == "AGENTS.md" and any(rule.parent == (root/value).parent and rule.name == "AGENTS.override.md" for rule in active):
            ignored.append({"path": value, "reason": "AGENT_GUIDE_OVERRIDDEN", "origins": origin})
            continue
        candidates[value] = list(dict.fromkeys(origin))
    selected, inspected, texts = [], 0, {}
    package_roots = {}
    rule_origins = {}
    attempted = set()
    sequence = {value: index for index, value in enumerate(candidates)}

    def capture(value, origin):
        nonlocal inspected
        if value in texts: return True
        if value in attempted: return False
        attempted.add(value)
        reason = _candidate_reason(root, value)
        if reason:
            ignored.append({"path": value, "reason": reason, "origins": origin});unknowns.append(f"{reason}: {value}");return False
        inspected += 1
        try:
            data = (root / value).read_bytes();content = data.decode("utf-8")
            if b"\0" in data: raise UnicodeError("NUL bytes")
        except (OSError, UnicodeError) as error:
            ignored.append({"path": value, "reason": "BINARY_OR_UNREADABLE_FILE", "origins": origin});unknowns.append(f"BINARY_OR_UNREADABLE_FILE: {value}: {error}");return False
        texts[value] = content
        selected.append({"path": value, "sha256": hashlib.sha256(data).hexdigest(), "origins": origin, "content_state": "CURRENT_WORKTREE", "dirty_tracked": value in dirty})
        if Path(value).name == "pubspec.yaml":
            try: manifest = yaml.safe_load(content)
            except yaml.YAMLError: manifest = None
            if isinstance(manifest, dict) and manifest.get("name"): package_roots[str(manifest["name"])] = (root/value).parent
        return True

    pending = list(candidates)
    deferred = []
    while pending:
        def priority(value):
            tier = 0 if intake_profile is None or value in required else 1 if Path(value).name in {'pubspec.yaml', 'pubspec.lock'} else 2
            return tier, -_path_score(value, query) if requirement else 0, sequence[value]
        pending.sort(key=priority)
        value = pending.pop(0)
        guide_paths = [rule.relative_to(root).as_posix() for rule in ancestor_agent_rules(root, root / value)]
        for rule in guide_paths: rule_origins.setdefault(rule, ["ancestor_rule"])
        needed = list(dict.fromkeys([rule for rule in guide_paths if rule not in texts] + ([] if value in texts else [value])))
        if inspected + len([path for path in needed if path not in attempted]) > max_files:
            deferred.append((value, guide_paths));ignored.append({"path": value, "reason": "FILE_BUDGET_EXHAUSTED", "origins": candidates[value]});unknowns.append(f"FILE_BUDGET_EXHAUSTED: {value}");continue
        missing = [rule for rule in guide_paths if rule not in texts and not capture(rule, rule_origins[rule])]
        if missing:
            ignored.append({"path": value, "reason": "REQUIRED_AGENT_GUIDE_UNAVAILABLE", "origins": candidates[value], "required_guides": missing});unknowns.append(f"REQUIRED_AGENT_GUIDE_UNAVAILABLE: {value}: {', '.join(missing)}");continue
        if not capture(value, candidates[value]): continue
        if intake_profile is not None and Path(value).name == 'pubspec.yaml':
            for reference in _local_manifests(value, texts[value]):
                if reference == '..' or reference.startswith('../') or reference.startswith('/') or '$' in reference:
                    unknowns.append(f'REQUIRED_LOCAL_MANIFEST_UNSAFE: {value}: {reference}')
                    continue
                if reference not in required:
                    required.append(reference)
                retired = [item for item in retired if item['path'] != reference]
                if reference not in candidates and reference not in texts and reference not in attempted:
                    if reference not in origins and len(origins) >= probe_limit:
                        unknowns.append(f'CANDIDATE_PROBE_BUDGET_EXHAUSTED: {reference}')
                        continue
                    origins.setdefault(reference, []).append('required_local_manifest')
                    candidates[reference] = ['required_local_manifest']
                    sequence[reference] = len(sequence)
                    pending.append(reference)
        if requirement:
            remaining = max(0, probe_limit - len(origins)) if probe_limit is not None else None
            for reference in _references(root, value, texts[value], package_roots, max_candidates=remaining, known_paths=set(origins) if intake_profile is not None else None):
                if reference not in candidates:
                    candidates[reference] = ["literal_reference"]
                    origins.setdefault(reference, ["literal_reference"])
                    sequence[reference] = len(sequence)
                    pending.append(reference)
    # Partial control context is useful when no complete source closure fits.
    # It is a fallback only, never an opportunity to displace a valid source.
    if not selected:
        for value, guides in deferred:
            for guide in guides:
                if inspected >= max_files: break
                if guide not in texts: capture(guide, ["ancestor_rule", "partial_control_context"])
            if inspected >= max_files: break
    ignored_paths = {item['path'] for item in ignored}
    for guide, origin in rule_origins.items():
        if guide in texts or guide in ignored_paths:
            continue
        reason = 'FILE_BUDGET_EXHAUSTED' if inspected >= max_files else 'UNSELECTED_SOURCE_CLOSURE'
        ignored.append({'path': guide, 'reason': reason, 'origins': origin})
        if reason == 'FILE_BUDGET_EXHAUSTED':
            unknowns.append(f'FILE_BUDGET_EXHAUSTED: {guide}')
    selected_paths_set = set(texts)
    if any(not set(rule.relative_to(root).as_posix() for rule in ancestor_agent_rules(root, root/item["path"])).issubset(selected_paths_set) for item in selected):
        raise ValueError("selected evidence lacks its active ancestor guide")
    selected_paths = [item["path"] for item in selected]
    if selected_paths:
        tracked, error = _git(root, "ls-files", "-z", "--", *selected_paths)
        tracked_paths = set(_names(tracked)) if not error else None
        if error:
            unknowns.append(f"GIT_TRACKED_STATE_UNAVAILABLE: {error}")
        for item in selected:
            item["tracked"] = item["path"] in tracked_paths if tracked_paths is not None else None
            if item["tracked"] is False:
                item["content_state"] = "UNTRACKED_EXPLICIT_FILE"
                unknowns.append(f"UNTRACKED_EXPLICIT_FILE: {item['path']}")
    if dirty:
        unknowns.append("DIRTY_WORKSPACE: observations include current worktree content beyond source SHA")
    version, version_path, dependency_pins, manifest_gaps = _manifest_facts(texts, project.primary_manifest)
    from agent_hub.projects.inventory import project_inventory
    inventory = project_inventory(texts, project.primary_repository_id, project.primary_manifest)
    unknowns.extend(inventory["unknowns"])
    unknowns.extend(manifest_gaps)
    if version is None:
        unknowns.append("VERSION_NOT_OBSERVED_IN_SELECTED_MANIFESTS")
    facts = project_facts(dict(texts)) if project_facts is not None else {}
    if intake_profile is not None:
        for item in selected:
            try:
                if hashlib.sha256((root / item['path']).read_bytes()).hexdigest() != item['sha256']:
                    unknowns.append(f'SOURCE_CHANGED_DURING_CAPTURE: {item["path"]}')
            except OSError:
                unknowns.append(f'SOURCE_CHANGED_DURING_CAPTURE: {item["path"]}')
        final_sha, error = _git(root, 'rev-parse', 'HEAD')
        if error or final_sha != git_results['source_sha']:
            unknowns.append('SOURCE_CHANGED_DURING_CAPTURE: HEAD')
    repository, metadata_mode, metadata_gaps = _target_repository(config, root, project.primary_repository_id)
    unknowns.extend(metadata_gaps)
    with tempfile.TemporaryDirectory(prefix="agent-hub-context-", dir="/private/tmp") as temporary:
        temporary_registry = Path(temporary) / "registry.json"
        temporary_registry.write_text(Workspace(workspace_root=root, allowed_paths=[root], excluded_paths=[], registry_path=temporary_registry, repositories=[repository]).model_dump_json(), encoding="utf-8")
        bounded_config = WorkspaceConfig(workspace_root=root, allowed_paths=[root], registry_path=temporary_registry, registry_storage_path=temporary_registry)
        state = {"requirement": requirement or f"{project_id} agent contracts {spec.get('ownership', '')} public interface release parser controller widget", "target_repository": project.primary_repository_id, "candidate_paths": selected_paths, "source_texts": dict(texts), "limits": {"max_files": max_files, "max_symbols": 80, "max_dependency_depth": 0}}
        context = build_context_analysis_graph(bounded_config).invoke(state)["context_package"]
        capabilities = build_capability_analysis_graph(bounded_config).invoke(state)["capability_analysis"]
    return {
        "project_id": project_id, "repository_id": project.primary_repository_id, "repository_root": str(root), "adapter": project.adapter,
        "status": "REFRESHED_WITH_GAPS" if unknowns else "REFRESHED", "source_sha": git_results["source_sha"].strip() or None, "branch": git_results["branch"].strip() or None,
        "manifest_versions": inventory["manifest_versions"], "primary_manifest": project.primary_manifest, "project_inventory": inventory,
        "version": version, "version_source": version_path, "dependency_pins": dependency_pins, "content_state": "CURRENT_WORKTREE", "acceptance": False,
        "workspace_dirty_paths": dirty, "worktree_dirty_paths": worktree, "index_dirty_paths": index,
        "untracked_inventory": "NOT_SCANNED_ONLY_EXPLICIT_FILES_CLASSIFIED", "recent_commit_limit": 6, "recent_changed_paths": recent,
        "selected_files": selected, "ignored_candidates": ignored, "unknowns": list(dict.fromkeys(unknowns)), "registry_metadata_mode": metadata_mode, "registry_metadata_freshness": repository.freshness,
        "requirement": requirement, "evidence_mode": "FROZEN_SOURCE_TEXTS",
        "source_snapshot_id": hashlib.sha256(json.dumps({"project_id": project_id, "source_sha": git_results["source_sha"].strip(), "files": {item["path"]: item["sha256"] for item in selected}}, sort_keys=True).encode()).hexdigest(),
        "scope": context["scope"], "metrics": {"candidate_files": len(set(origins) | set(rule_origins)), "rule_candidates": len(rule_origins), "inspected_files": inspected, "selected_files": len(selected), "max_files": max_files, "no_walk": True, "source_discovery_performed": False, "candidate_probe_limit": probe_limit},
        "context_package": context, "capability_analysis": capabilities,
        "retired_candidates": retired, "required_files": required, "project_facts": facts,
    }


def refresh_agent_contexts(project_ids: list[str] | None = None, output_path: Path = DEFAULT_OUTPUT, max_files: int = 24, registry_path: Path | None = None, *, requirement: str | None = None) -> dict:
    """Save bounded source observations; this grants no execution or acceptance.

    The registry argument identifies projects.json. Workspace registries are
    loaded as cached metadata and never overwritten or refreshed.
    """
    if isinstance(max_files, bool) or not isinstance(max_files, int) or not 1 <= max_files <= 64:
        raise ValueError("max_files must be an integer between 1 and 64")
    if requirement is not None and (not isinstance(requirement, str) or not requirement.strip()):
        raise ValueError("requirement must be nonempty text")
    registry_path = Path(os.environ.get("AGENT_HUB_PROJECT_REGISTRY") or registry_path or DEFAULT_REGISTRY).expanduser().resolve()
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    output = Path(output_path).expanduser().resolve()
    _validate_output(output, registry_path, payload)
    entries = payload.get("projects", {})
    aliases = payload.get("aliases", {})
    selected_ids = project_ids if project_ids is not None else [key for key, entry in entries.items() if isinstance(entry, dict) and isinstance(entry.get("agent_context"), dict)]
    selected_ids = list(dict.fromkeys(aliases.get(key, key) for key in selected_ids))
    protected_outputs = {registry_path}
    projects = []
    for project_id in selected_ids:
        entry = entries.get(project_id)
        if not isinstance(entry, dict) or not isinstance(entry.get("agent_context"), dict):
            projects.append({"project_id": project_id, "status": "UNKNOWN_PROJECT_OR_CONTEXT_POLICY", "acceptance": False, "unknowns": ["No registered agent_context policy"]})
            continue
        try:
            projects.append(_refresh_project(project_id, entry, registry_path, max_files, protected_outputs, requirement))
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            projects.append({"project_id": project_id, "status": "CONTEXT_REFRESH_FAILED", "acceptance": False, "unknowns": [str(error)]})
    if output in protected_outputs:
        raise ValueError("agent context output must not overwrite a project or workspace registry")
    snapshot = {
        "schema_version": "managed-agent-context.v1", "generated_at": datetime.now(UTC).isoformat(),
        "read_only_business_repositories": True, "acceptance": False, "evidence_authority": "SOURCE_OBSERVATION_ONLY",
        "snapshot_scope": "scoped_snapshot_not_full_registry", "no_walk": True,
        "budget": {"max_files_per_project": max_files, "recent_commits_per_project": 6}, "projects": projects,
        "summary": {"projects": len(projects), "refreshed": sum(item["status"].startswith("REFRESHED") for item in projects), "selected_files": sum(len(item.get("selected_files", [])) for item in projects), "unknowns": sum(len(item.get("unknowns", [])) for item in projects)},
    }
    _write_snapshot(output, snapshot)
    return snapshot


def _local_manifests(value: str, text: str) -> list[str]:
    """Follow only path/workspace literals in a captured manifest, never list dirs."""
    try:
        payload = yaml.safe_load(text)
        if not isinstance(payload, dict):
            return []
        base = posixpath.dirname(value)
        paths = []
        for member in payload.get('workspace', []) if isinstance(payload.get('workspace', []), list) else []:
            if isinstance(member, str):
                paths.append(posixpath.normpath(posixpath.join(base, member, 'pubspec.yaml')))
        for section in ('dependencies', 'dev_dependencies', 'dependency_overrides'):
            deps = payload.get(section, {})
            if not isinstance(deps, dict):
                continue
            for spec in deps.values():
                if isinstance(spec, dict) and isinstance(spec.get('path'), str):
                    paths.append(posixpath.normpath(posixpath.join(base, spec['path'], 'pubspec.yaml')))
        return list(dict.fromkeys(paths))
    except yaml.YAMLError:
        return []
