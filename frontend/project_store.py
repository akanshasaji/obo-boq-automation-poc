"""Small filesystem project store for the POC; no database required."""
from __future__ import annotations
import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = Path(os.getenv('OBO_STORAGE_ROOT', str(ROOT))).resolve()
OUTPUT_ROOT = DATA_ROOT / 'output'
ENQUIRY_ROOT = DATA_ROOT / 'enquiries'
RETENTION_DAYS = max(1, int(os.getenv('OBO_RETENTION_DAYS', '5')))


def now():
    return datetime.now(timezone.utc)


def slug(name):
    return (re.sub(r'[^a-zA-Z0-9_-]+', '-', name).strip('-')[:45] or 'project').lower()


def atomic_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, prefix='.tmp-', suffix='.json', delete=False) as f:
        temp = Path(f.name)
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def paths(project_id):
    if not re.fullmatch(r'[a-z0-9_-]+', project_id):
        raise ValueError('Invalid project ID')
    return OUTPUT_ROOT / project_id, ENQUIRY_ROOT / project_id


def create(name, uploaded_bytes):
    project_id = f'{slug(name)}-{uuid.uuid4().hex[:12]}'
    out, enquiry = paths(project_id)
    enquiry.mkdir(parents=True, exist_ok=False)
    out.mkdir(parents=True, exist_ok=False)
    enquiry_path = enquiry / 'customer_enquiry.xlsx'
    enquiry_path.write_bytes(uploaded_bytes)
    metadata = dict(id=project_id, name=name.strip(), created_at=now().isoformat(), status='processing', revision=0)
    atomic_json(out / 'project.json', metadata)
    return metadata, enquiry_path, out


def get(project_id):
    out, _ = paths(project_id)
    return json.loads((out / 'project.json').read_text(encoding='utf-8'))


def update(project_id, **fields):
    metadata = get(project_id)
    metadata.update(fields)
    atomic_json(paths(project_id)[0] / 'project.json', metadata)
    return metadata


def list_projects():
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    items = []
    for p in OUTPUT_ROOT.iterdir():
        if not p.is_dir() or not (p / 'project.json').is_file():
            continue
        try:
            data = json.loads((p / 'project.json').read_text(encoding='utf-8'))
            if data.get('id') == p.name:
                items.append(data)
        except (ValueError, OSError):
            continue
    return sorted(items, key=lambda x: x.get('created_at', ''), reverse=True)


def save_review(project_id, dataframe, expected_revision):
    """Optimistic concurrency: refuse to overwrite another session's edits."""
    meta = get(project_id)
    if meta.get('revision', 0) != expected_revision:
        raise RuntimeError('This project was updated in another session. Reopen it before editing.')
    rows = json.loads(dataframe.to_json(orient='records'))
    atomic_json(paths(project_id)[0] / 'review_state.json', {'revision': expected_revision + 1, 'rows': rows})
    update(project_id, revision=expected_revision + 1, reviewed=sum(r['Status'] != 'Needs review' for r in rows), approved=sum(r['Status'] == 'Approved' for r in rows))
    return expected_revision + 1


def load_review_state(project_id):
    path = paths(project_id)[0] / 'review_state.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None


def delete_project(project_id):
    """Delete one managed project and its enquiry, never arbitrary filesystem paths."""
    out, enquiry = paths(project_id)
    metadata = get(project_id)  # Must be a registered project.
    if metadata.get('id') != project_id:
        raise ValueError('Project identity mismatch')
    if metadata.get('status') == 'processing':
        raise RuntimeError('Cannot delete a project while it is processing')
    for target, root in ((out, OUTPUT_ROOT), (enquiry, ENQUIRY_ROOT)):
        root = root.resolve()
        if target.is_symlink() or target.resolve().parent != root:
            raise ValueError('Unsafe project path')
    shutil.rmtree(out)
    if enquiry.exists():
        shutil.rmtree(enquiry)


def cleanup_expired(reference=None):
    """Delete only managed projects older than retention, never processing projects."""
    reference = reference or now()
    removed = []
    for meta in list_projects():
        try:
            created = datetime.fromisoformat(meta['created_at'])
            if created.tzinfo is None:
                continue
            if meta.get('status') == 'processing' or reference - created < timedelta(days=RETENTION_DAYS):
                continue
            out, enquiry = paths(meta['id'])
            shutil.rmtree(out)
            if enquiry.exists():
                shutil.rmtree(enquiry)
            removed.append(meta['id'])
        except (KeyError, ValueError, OSError):
            continue
    return removed
