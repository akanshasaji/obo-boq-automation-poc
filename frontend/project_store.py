"""Persistent Supabase project store with local temporary pipeline workspace.

Public functions retain the existing frontend API. No changes to engine needed.
"""
from __future__ import annotations
import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from .supabase_storage import SupabaseStorage, _setting

ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = Path(_setting('OBO_STORAGE_ROOT', str(ROOT))).resolve()
# Runtime scratch space is intentionally not committed to Git.
OUTPUT_ROOT = DATA_ROOT / 'output'
ENQUIRY_ROOT = DATA_ROOT / 'enquiries'
RETENTION_DAYS = max(1, int(_setting('OBO_RETENTION_DAYS', '5')))


def client():
    return SupabaseStorage()


def now():
    return datetime.now(timezone.utc)


def slug(name):
    return (re.sub(r'[^a-zA-Z0-9_-]+', '-', name).strip('-')[:45] or 'project').lower()


def paths(project_id):
    if not isinstance(project_id, str) or not re.fullmatch(r'[a-z0-9_-]+', project_id):
        raise ValueError('Invalid project ID')
    return OUTPUT_ROOT / project_id, ENQUIRY_ROOT / project_id


def _safe_remove(project_id):
    out, enquiry = paths(project_id)
    for target, root in ((out, OUTPUT_ROOT), (enquiry, ENQUIRY_ROOT)):
        root.mkdir(parents=True, exist_ok=True)
        if target.is_symlink() or target.resolve().parent != root.resolve():
            raise ValueError('Unsafe project path')
        if target.exists():
            shutil.rmtree(target)


def create(name, uploaded_bytes):
    project_id = f'{slug(name)}-{uuid.uuid4().hex[:12]}'
    out, enquiry = paths(project_id)
    enquiry.mkdir(parents=True, exist_ok=False)
    out.mkdir(parents=True, exist_ok=False)
    enquiry_path = enquiry / 'customer_enquiry.xlsx'
    enquiry_path.write_bytes(uploaded_bytes)
    metadata = dict(id=project_id, name=name.strip(), created_at=now().isoformat(),
                    status='processing', revision=0, reviewed=0, approved=0)
    try:
        remote = client()
        remote.put(f'{project_id}/enquiry/customer_enquiry.xlsx', uploaded_bytes,
                   'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        remote.insert_project(metadata)
    except Exception:
        # Failed creation must not leave a visible half-created project.
        _safe_remove(project_id)
        raise
    return metadata, enquiry_path, out


def get(project_id):
    paths(project_id)
    return client().get_project(project_id)


def update(project_id, **fields):
    paths(project_id)
    allowed = {'status', 'error'}
    if set(fields) - allowed:
        raise ValueError('Unsupported metadata update')
    client().update_project(project_id, fields)
    return get(project_id)


def list_projects():
    return client().list_projects()


def publish_outputs(project_id):
    """Upload every generated file before marking the project complete."""
    out, _ = paths(project_id)
    required = (out / 'stage2' / 'stage2_offer_review.json',
                out / 'stage2' / 'candidate_shortlists.json')
    if not all(p.is_file() for p in required):
        raise RuntimeError('Pipeline results are incomplete')
    remote = client()
    for file in sorted(out.rglob('*')):
        if file.is_file() and not file.is_symlink():
            relative = file.relative_to(out).as_posix()
            remote.put(f'{project_id}/output/{relative}', file.read_bytes(),
                       'application/json' if file.suffix == '.json' else 'application/octet-stream')
    remote.update_project(project_id, {'status': 'complete', 'error': None})


def restore_outputs(project_id):
    """Download saved outputs to local scratch space for existing load_review()."""
    out, _ = paths(project_id)
    remote = client()
    if remote.get_project(project_id).get('status') != 'complete':
        raise RuntimeError('Project is not complete')
    objects = remote.list_objects(f'{project_id}/output')
    if not objects:
        raise RuntimeError('No saved outputs in Supabase')
    prefix = f'{project_id}/output/'
    for obj in objects:
        if not obj.startswith(prefix):
            continue
        relative = obj[len(prefix):]
        target = out / relative
        if not relative or '..' in Path(relative).parts or target.resolve().is_relative_to(out.resolve()) is False:
            raise ValueError('Unsafe stored file path')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(remote.get_bytes(obj))
    return out


def save_review(project_id, dataframe, expected_revision):
    rows = json.loads(dataframe.to_json(orient='records'))
    return client().save_review(project_id, expected_revision, rows,
        sum(r['Status'] != 'Needs review' for r in rows),
        sum(r['Status'] == 'Approved' for r in rows))


def load_review_state(project_id):
    meta = get(project_id)
    if meta.get('review_rows') is None:
        return None
    return {'revision': meta['revision'], 'rows': meta['review_rows']}


def delete_project(project_id):
    meta = get(project_id)
    if meta['id'] != project_id:
        raise ValueError('Project identity mismatch')
    if meta['status'] == 'processing':
        raise RuntimeError('Cannot delete a project while processing')
    client().delete_project(project_id)
    _safe_remove(project_id)


def cleanup_expired(reference=None):
    reference = reference or now()
    removed = []
    for meta in list_projects():
        try:
            created = datetime.fromisoformat(meta['created_at'].replace('Z', '+00:00'))
            if meta['status'] == 'processing' or reference - created < timedelta(days=RETENTION_DAYS):
                continue
            delete_project(meta['id'])
            removed.append(meta['id'])
        except (KeyError, ValueError, OSError, RuntimeError):
            continue
    return removed
