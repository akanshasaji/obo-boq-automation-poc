import importlib.util
from pathlib import Path
import sys
from types import ModuleType
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
frontend = ModuleType('frontend')
frontend.__path__ = [str(BASE / 'frontend')]
sys.modules.setdefault('frontend', frontend)
for name in ('supabase_storage', 'project_store'):
    spec = importlib.util.spec_from_file_location('frontend.' + name, BASE / 'frontend' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    sys.modules['frontend.' + name] = module
    spec.loader.exec_module(module)
store = sys.modules['frontend.project_store']


def test_paths_reject_traversal():
    for name in ('../outside', 'x/y', '', '.hidden'):
        try:
            store.paths(name)
        except ValueError:
            continue
        assert False, name


def test_save_review_uses_atomic_revision():
    class FakeFrame:
        def to_json(self, orient):
            assert orient == 'records'
            return '[{"Status":"Approved"},{"Status":"Needs review"}]'
    class Remote:
        def save_review(self, pid, rev, rows, reviewed, approved):
            assert (pid, rev, reviewed, approved) == ('p-123', 2, 1, 1)
            return 3
    with patch.object(store, 'client', return_value=Remote()):
        assert store.save_review('p-123', FakeFrame(), 2) == 3


def test_publish_outputs_only_marks_complete_after_upload(tmp_path):
    with patch.object(store, 'OUTPUT_ROOT', tmp_path / 'output'), patch.object(store, 'ENQUIRY_ROOT', tmp_path / 'enquiries'):
        out, _ = store.paths('example-123')
        (out / 'stage2').mkdir(parents=True)
        (out / 'stage2' / 'stage2_offer_review.json').write_text('[]')
        (out / 'stage2' / 'candidate_shortlists.json').write_text('{}')
        class Remote:
            def __init__(self): self.calls = []
            def put(self, name, content, mime): self.calls.append(('put', name))
            def update_project(self, pid, fields): self.calls.append(('update', fields['status']))
        remote = Remote()
        with patch.object(store, 'client', return_value=remote):
            store.publish_outputs('example-123')
        assert remote.calls[-1] == ('update', 'complete')
        assert len([x for x in remote.calls if x[0] == 'put']) == 2
