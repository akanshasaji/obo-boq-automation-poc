import pandas as pd
import pytest
from frontend.review_data import prepare_review, apply_article, validate_review


def test_review_approval_and_candidate_validation():
    offer = [{'requirement_id':'REQ-001','original_description':'tray','parts':[{'article_number':'123','article_type':'ABC'}],'customer_quantities':[{'value':5,'unit':'pcs'}],'deviations':[]}]
    candidates = {'REQ-001': {'direct_candidates':[{'article_number':'123','article_type':'ABC','original_description':'tray ABC'}]}}
    df, choices = prepare_review(offer, candidates)
    assert len(df) == 1
    assert df.iloc[0]['Total Quantity'] == 5
    df.loc[0,'Status'] = 'Approved'
    assert validate_review(df, choices) == []
    with pytest.raises(ValueError):
        apply_article(df, choices, 'REQ-001', '999')
