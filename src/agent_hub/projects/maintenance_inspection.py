"""Comparison and reporting for bounded sync-plan observations."""
from __future__ import annotations

from agent_hub.projects.decomposition_config import AGENT_HUB_ROOT

ARTIFACT_ROOT = AGENT_HUB_ROOT / '.maintenance'


def comparison_status(scope: dict, previous: dict | None) -> str:
    if previous is None:
        return 'NO_PREVIOUS_OBSERVATION'
    if previous.get('inspection_scope') != scope:
        return 'INCOMPARABLE'
    return 'COMPARED'


def source_dirty(project: dict) -> bool | None:
    files = project.get('selected_files', [])
    if project.get('workspace_dirty_paths') or any(file.get('tracked') is False for file in files):
        return True
    if 'workspace_dirty_paths' not in project or any(
        gap.startswith(('GIT_WORKTREE_PATHS_UNAVAILABLE', 'GIT_INDEX_PATHS_UNAVAILABLE',
                        'GIT_TRACKED_STATE_UNAVAILABLE'))
        for gap in project.get('unknowns', [])
    ):
        return None
    return False


def evidence(project: dict) -> dict:
    paths = [item['path'] for item in project.get('selected_files', [])]
    physical = {'status': 'NOT_VERIFIED', 'source_sha': None}
    if project['project_id'] == 'esp-controller':
        physical = {
            'status': 'MAINTAINER_CONFIRMED',
            'version': '0.1.0',
            'scope': 'ESP-Hi beta on physical hardware',
            'provenance': 'Maintainer confirmation supplied in the maintenance task',
            'source_sha': None,
        }
    historical_paths = [path for path in paths if path.startswith('docs/evidence/')]
    return {
        'source_observation': {
            'status': project['status'],
            'source_sha': project.get('source_sha'),
            'dirty': source_dirty(project),
            'dirty_coverage': 'TRACKED_AND_EXPLICIT_UNTRACKED_ONLY',
            'cached_metadata': 'UNVERIFIED_FOR_CURRENT_SHA'
            if project.get('registry_metadata_mode') == 'CACHED_TARGET_METADATA'
            else 'NO_TARGET_CACHE_OBSERVED',
            'cache_freshness': project.get('registry_metadata_freshness'),
            'historical_evidence_paths': historical_paths,
            'historical_evidence_status': (
                'UNVERIFIED_FOR_CURRENT_SHA' if historical_paths else 'NOT_OBSERVED'
            ),
        },
        'software_tests': {'status': 'NOT_RUN', 'source_sha': None},
        'ci_release': {
            'status': 'NOT_VERIFIED',
            'source_sha': None,
            'declaration_status': project.get('project_facts', {}).get('release_contract', {}).get('status'),
            'workflow_paths_observed': [path for path in paths if path.startswith('.github/workflows/')],
        },
        'physical_device': physical,
    }


def comparable_facts(project: dict) -> dict:
    """Exclude capture timing, graph diagnostics and previous-run metadata."""
    return {
        'head': project.get('source_sha'),
        'branch': project.get('branch'),
        'version': project.get('version'),
        'files': {file['path']: file['sha256'] for file in project.get('selected_files', [])},
        'worktree_dirty_paths': project.get('worktree_dirty_paths'),
        'index_dirty_paths': project.get('index_dirty_paths'),
        'dependency_pins': project.get('dependency_pins'),
        'project_facts': project.get('project_facts'),
        'status': project['status'],
        'blockers': project['blockers'],
        'gaps': project['gaps'],
        'warnings': project['warnings'],
        'evidence': project['inspection_evidence'],
        'runtime_checkpoint': project.get('runtime_checkpoint'),
    }


def project_delta(project: dict, previous: dict | None, status: str) -> dict:
    if previous is None or not isinstance(previous.get('inspection_evidence'), dict):
        return {'status': 'INCOMPARABLE' if status == 'COMPARED' else status, 'changed_fields': []}
    if project.get('inspection_selection') != previous.get('inspection_selection'):
        return {'status': 'INCOMPARABLE', 'reason': 'PROJECT_SELECTION_CHANGED', 'changed_fields': []}
    old, new = comparable_facts(previous), comparable_facts(project)
    old_files, new_files = old['files'], new['files']
    fields = sorted(key for key in new if key != 'files' and old.get(key) != new[key])
    if not old['head']:
        previous_source_status = 'UNKNOWN_SHA'
    elif old['head'] != new['head']:
        previous_source_status = 'HISTORICAL_SHA'
    elif fields or old_files != new_files:
        previous_source_status = 'SAME_SHA_DIFFERENT_OBSERVATION'
    else:
        previous_source_status = 'SAME_SHA'
    return {
        'status': 'COMPARED',
        'changed_fields': fields,
        'previous_head': old['head'],
        'previous_source_status': previous_source_status,
        'files': {
            'newly_observed': sorted(new_files.keys() - old_files.keys()),
            'no_longer_observed': sorted(old_files.keys() - new_files.keys()),
            'content_changed': sorted(
                path for path in old_files.keys() & new_files.keys() if old_files[path] != new_files[path]
            ),
        },
    }


def next_step(project: dict) -> dict:
    if project['blockers']:
        action, detail = 'Resolve the required input and rerun', project['blockers'][0]
    elif project['gaps']:
        action, detail = 'Investigate the first observation gap', project['gaps'][0]
    else:
        action, detail = 'Compare the next maintenance capture', None
    return {'owner': project['project_id'], 'action': action, 'detail': detail}


def summary_row(project: dict, captured_at: str) -> dict:
    delta = project['inspection_delta']
    return {
        'project_id': project['project_id'],
        'status': project['status'],
        'branch': project.get('branch'),
        'head': project.get('source_sha'),
        'dirty': project['inspection_evidence']['source_observation']['dirty'],
        'captured_at': captured_at,
        'files_observed': len(project.get('selected_files', [])),
        'blockers': project['blockers'],
        'gaps': len(project['gaps']),
        'comparison': delta['status'],
        'changed_fields': delta['changed_fields'],
        'file_changes': {kind: len(paths) for kind, paths in delta.get('files', {}).items()},
        'software_tests': project['inspection_evidence']['software_tests']['status'],
        'ci_release': project['inspection_evidence']['ci_release']['status'],
        'physical_device': project['inspection_evidence']['physical_device']['status'],
        'next_step': project['next_step'],
    }
