"""Manage video checkpoints and recover compatible interrupted analysis."""
import copy
import hashlib
import json
import os
import uuid
from pathlib import Path


WORKFLOW_VERSION = 1


def request_fingerprint(video_path, options):
    stat = os.stat(video_path)
    identity = [WORKFLOW_VERSION, os.path.realpath(video_path), stat.st_size, stat.st_mtime_ns, options]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def recovery_fields(state, fingerprint, *, interrupted=False):
    statuses = ('failed', 'queued', 'running') if interrupted else ('failed',)
    if (not isinstance(state, dict) or state.get('status') not in statuses
            or state.get('analysis_request_fingerprint') != fingerprint):
        return {}
    names = {'primary_grounding_responses', 'observation_contract_version',
             'full_video_outline', 'full_video_outline_complete', 'grounding_recovery_responses',
             'supplemental_observation_cache', 'grounded_gap_responses', 'evidence_writing_batches',
             'evidence_text_audit', 'grounded_narration_audit'}
    return copy.deepcopy({k: v for k, v in state.items() if k in names or k.endswith('_checkpoint')})


def indexed_task(directory, fingerprint):
    path = os.path.join(directory, fingerprint + '.json')
    try:
        with open(path, encoding='utf-8') as handle:
            record = json.load(handle)
        return record['task_id']
    except (OSError, ValueError, TypeError, KeyError):
        return None


def load_recovery(directory, fingerprint, load_state, *, interrupted=False):
    task_id = indexed_task(directory, fingerprint)
    try:
        fields = recovery_fields(load_state(task_id), fingerprint, interrupted=interrupted) if task_id else {}
        return (task_id, fields) if fields else (None, {})
    except (OSError, ValueError, TypeError, KeyError):
        return None, {}


def remember_analysis(directory, fingerprint, task_id):
    from task_store import _atomic_write_json
    _atomic_write_json(os.path.join(directory, fingerprint + '.json'), {'task_id': task_id})


def video_checkpoint_directory(directory, video_name):
    key = hashlib.sha256(os.path.normcase(video_name).encode()).hexdigest()
    return Path(directory) / 'videos' / key


def video_checkpoint_generation(directory):
    try:
        return json.loads((directory / 'generation').read_text(encoding='ascii'))
    except FileNotFoundError:
        return ''


def reset_video_generation(directory):
    from task_store import _atomic_write_json

    generation = uuid.uuid4().hex
    _atomic_write_json(str(directory / 'generation'), generation)
    return generation


def verified_observation_history(job_directory, fingerprint, video_path, evidence_version, load_state):
    """Yield verified inventories from successful runs of this exact request."""
    if not fingerprint:
        return
    stat = os.stat(video_path)
    identity = [os.path.realpath(video_path), stat.st_size, stat.st_mtime_ns]
    for path in sorted(Path(job_directory).glob('*.json'), key=lambda row: row.stat().st_mtime,
                       reverse=True):
        try:
            with path.open(encoding='utf-8') as handle:
                record = json.load(handle)
            if (record.get('status') != 'success' or record.get('task_kind') != 'analysis'
                    or record.get('analysis_request_fingerprint') != fingerprint):
                continue
            state = load_state(path.stem) or {}
            chapter = state.get('chapter_evidence_checkpoint') or {}
            if chapter.get('evidence_contract_version') != evidence_version:
                continue
            observations = state.get('verified_source_observations')
            if not observations:
                archive_path = (state.get('source_shot_archive') or {}).get('path')
                if not archive_path:
                    continue
                with open(archive_path, encoding='utf-8') as handle:
                    archive = json.load(handle)
                if archive.get('source_identity') != identity:
                    continue
                observations = archive.get('observations')
            if isinstance(observations, list) and observations:
                yield path.stem, observations, state.get('evidence_writing_batches') or {}
        except (OSError, TypeError, ValueError):
            continue
