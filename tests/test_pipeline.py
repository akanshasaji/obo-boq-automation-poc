"""No API calls: verify module imports and orchestration with mocked stage functions."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pandas as pd
from engine import stage1, stage2
from engine.pipeline import run_pipeline


def test_real_module_imports():
    assert callable(stage1.read_workbook)
    assert callable(stage2.match_requirements)


def test_pipeline_wiring(tmp_path):
    enquiry = tmp_path / 'input.xlsx'
    index = tmp_path / 'index.npz'
    enquiry.touch(); index.touch()
    req = SimpleNamespace(model_dump=lambda **kwargs: {'requirement_id': 'R1'})
    extraction = SimpleNamespace(requirements=[req])
    matches = SimpleNamespace(systems=[SimpleNamespace(model_dump=lambda **kwargs: {'system_id': 'S1'})])
    with (patch.object(stage1, 'read_workbook', return_value={'sheets': []}),
          patch.object(stage1, 'extract_requirements', return_value=(extraction, {'model': 'mock'})),
          patch.object(stage1, 'validate_extraction', return_value=pd.DataFrame()),
          patch.object(stage1, 'export_extraction', return_value={}),
          patch.object(stage2, 'load_article_index', return_value={'articles': []}),
          patch.object(stage2, 'retrieve_candidates', return_value={'R1': {}}),
          patch.object(stage2, 'match_requirements', return_value=matches),
          patch.object(stage2, 'verify_articles', return_value=[{'requirement_id': 'R1'}]),
          patch.object(stage2, 'calculate_quantities', return_value=[{'requirement_id': 'R1'}]),
          patch.object(stage2, 'export_matches') as export):
        result = run_pipeline(enquiry, index, tmp_path / 'output')
    assert len(result['offer']) == 1
    assert export.call_count == 1
