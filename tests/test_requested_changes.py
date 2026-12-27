import json
from io import BytesIO
import pandas as pd
import pytest
from openpyxl import load_workbook
from frontend import project_store as store
from frontend.review_data import prepare_review, apply_article
from frontend.exporter import create_workbook
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / 'data' / 'boq_template.xlsx'

def test_switch_article_updates_description():
    offer = [{'requirement_id':'REQ-1','original_description':'Tray','parts':[{'article_number':'111','article_type':'A'}], 'customer_quantities':[{'value':12,'unit':'m'}]}]
    shortlist = {'REQ-1':{'direct_candidates':[{'article_number':'111','article_type':'A','enhanced_description':'Description A','uom':'m'}, {'article_number':'222','article_type':'B','enhanced_description':'Description B','uom':'m'}]}}
    df, choices = prepare_review(offer, shortlist)
    changed = apply_article(df, choices, 'REQ-1', '222')
    assert changed.iloc[0]['OBO Description'] == 'Description B'
    assert changed.iloc[0]['Article type'] == 'B'


def test_units_in_export():
    df = pd.DataFrame([{'Requirement ID':'REQ-1','Status':'Approved','Customer Specification':'Tray','Article type':'A','Article No':'111','OBO Description':'Description A','Total Quantity':12,'Unit (review only)':'m','Additional Components':json.dumps([{'included':True,'article_number':'222','article_type':'Connector','description':'Connector desc','quantity':4,'unit':'st'}])}])
    data, _ = create_workbook(df, 'Test', TEMPLATE)
    ws = load_workbook(BytesIO(data))['BOQ']
    assert ws['F7'].value == '12 m'
    assert ws['F8'].value == '4 st'


def test_delete_only_selected_project(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'OUTPUT_ROOT', tmp_path/'output')
    monkeypatch.setattr(store, 'ENQUIRY_ROOT', tmp_path/'enquiries')
    one, one_file, one_out = store.create('One', b'one')
    two, two_file, two_out = store.create('Two', b'two')
    store.update(one['id'], status='complete')
    store.update(two['id'], status='complete')
    with pytest.raises(ValueError):
        store.delete_project('../two')
    store.delete_project(one['id'])
    assert not one_out.exists() and not one_file.exists()
    assert two_out.exists() and two_file.exists()
    with pytest.raises(FileNotFoundError):
        store.delete_project(one['id'])
