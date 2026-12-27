import tempfile
from pathlib import Path
from datetime import timedelta
import pandas as pd
from frontend import project_store as s

def test_store(tmp_path):
    s.OUTPUT_ROOT = tmp_path / 'output'
    s.ENQUIRY_ROOT = tmp_path / 'enquiries'
    meta, enquiry, out = s.create('NBCC Test', b'test')
    assert enquiry.read_bytes() == b'test'
    assert len(s.list_projects()) == 1
    s.update(meta['id'], status='complete')
    df = pd.DataFrame([{'Requirement ID':'REQ-001','Status':'Approved','Total Quantity':10}])
    assert s.save_review(meta['id'],df,0)==1
    assert s.load_review_state(meta['id'])['rows'][0]['Status']=='Approved'
    try:
        s.save_review(meta['id'],df,0)
        assert False
    except RuntimeError:
        pass
    removed=s.cleanup_expired(reference=s.now()+timedelta(days=6))
    assert meta['id'] in removed and not out.exists() and not enquiry.exists()
