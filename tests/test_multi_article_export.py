import json
from io import BytesIO
from pathlib import Path
import pandas as pd
from openpyxl import load_workbook
from frontend.exporter import create_workbook
from frontend.review_data import validate_review

TEMPLATE = Path(__file__).resolve().parents[1] / 'data' / 'boq_template.xlsx'

def test_original_template_and_multiple_articles():
    extras = [{'article_number': '6067611', 'article_type': 'RWVL 60 FT', 'description': 'Connector', 'quantity': 30, 'included': True}]
    df = pd.DataFrame([{'Requirement ID':'REQ-001', 'Status':'Approved', 'Customer Specification':'300mm tray', 'Article No':'6056679', 'Article type':'SKS 630 FT', 'OBO Description':'Tray', 'Total Quantity':100, 'Additional Components':json.dumps(extras)}])
    assert validate_review(df, {'REQ-001':{'6056679':{}, '6067611':{}}}) == []
    data, warnings = create_workbook(df, 'My Project', TEMPLATE)
    wb = load_workbook(BytesIO(data))
    original = load_workbook(TEMPLATE)
    assert wb['Cover Sheet']['E10'].value == 'My Project'
    assert wb['Cover Sheet']['E15'].value is None
    assert wb['BOQ']['B6'].font.name == original['BOQ']['B6'].font.name
    assert wb['BOQ']['B7'].value == '300mm tray'
    assert wb['BOQ']['D7'].value == '6056679'
    assert wb['BOQ']['D8'].value == '6067611'
    assert wb['BOQ']['F8'].value == 30
    assert wb['G T&C']['D1'].value == original['G T&C']['D1'].value
