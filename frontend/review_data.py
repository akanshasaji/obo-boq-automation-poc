"""Pure review adapter: no OpenAI calls or Streamlit dependencies."""
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


@lru_cache(maxsize=4)
def load_article_catalogue(index_path):
    """Read the canonical article records from the existing NPZ index once."""
    with np.load(index_path, allow_pickle=False) as index:
        articles = json.loads(str(index["articles_json"].item()))
    return {str(item["article_number"]).strip(): item for item in articles}


def catalogue_candidate(candidate, catalogue):
    """Use the selected article number to obtain its own catalogue identity."""
    number = str(candidate.get("article_number", "")).strip()
    canonical = catalogue.get(number)
    if canonical is None:
        # Do not present another article's possibly incorrect shortlist description.
        return {**candidate, "enhanced_description": "", "original_description": "",
                "article_type": candidate.get("article_type", ""),
                "catalogue_verified": False}
    return {**candidate,
            "article_type": canonical.get("article_type", ""),
            "enhanced_description": canonical.get("enhanced_description", ""),
            "original_description": canonical.get("original_description", ""),
            "uom": canonical.get("uom", ""),
            "catalogue_verified": True}


def prepare_review(offer_rows, candidate_shortlists, article_index_path=None):
    rows, choices = [], {}
    catalogue = load_article_catalogue(str(Path(article_index_path).resolve())) if article_index_path else None
    for r in offer_rows:
        rid = r['requirement_id']
        pool = candidate_shortlists.get(rid, {})
        candidates = {}
        for group in ('direct_candidates', 'assembly_candidates', 'straight_connector_candidates', 'unknown_family_fallback', 'customer_article'):
            for item in pool.get(group, []):
                no = str(item.get('article_number', '')).strip()
                if no:
                    candidates[no] = item
        for part in r.get('parts', []):
            no = str(part.get('article_number', '')).strip()
            if no and no not in candidates:
                candidates[no] = {'article_number': no, 'article_type': part.get('article_type', ''), 'enhanced_description': part.get('supply_evidence', '')}
        # Canonical catalogue fields override any mismatched shortlist descriptions.
        if catalogue is not None:
            candidates = {number: catalogue_candidate(item, catalogue)
                          for number, item in candidates.items()}
        choices[rid] = candidates
        primary = next((str(p.get('article_number', '')).strip() for p in r.get('parts', []) if p.get('article_number')), '')
        qtys = r.get('customer_quantities') or []
        qty = qtys[0].get('value') if len(qtys) == 1 else None
        unit = qtys[0].get('unit', '') if len(qtys) == 1 else ''
        item = candidates.get(primary, {})
        rows.append({
            'Requirement ID': rid,
            'Customer Specification': r.get('original_description', ''),
            'Article No': primary,
            'Article type': item.get('article_type') or next((p.get('article_type', '') for p in r.get('parts', []) if str(p.get('article_number')) == primary), ''),
            'OBO Description': item.get('enhanced_description') or item.get('original_description', ''),
            'Total Quantity': qty,
            'Unit (review only)': unit,
            'Status': 'Needs review',
            'Warnings': '; '.join(r.get('deviations') or []),
            'Reason': r.get('selection_reason', ''),
            'Review questions': '; '.join(r.get('review_questions') or []),
            'Commercial preference': r.get('commercial_preferred_article_number') or '',
            'Technical alternative': r.get('technical_alternative_article_number') or '',
            'Additional Components': '[]',
        })
    return pd.DataFrame(rows), choices


def apply_article(df, choices, requirement_id, article_no):
    if article_no not in choices.get(requirement_id, {}):
        raise ValueError('Article must be selected from the validated candidate list')
    if choices[requirement_id][article_no].get('catalogue_verified') is False:
        raise ValueError('Article not verified in the article index')
    result = df.copy()
    mask = result['Requirement ID'] == requirement_id
    candidate = choices[requirement_id][article_no]
    result.loc[mask, 'Article No'] = article_no
    result.loc[mask, 'Article type'] = candidate.get('article_type', '')
    result.loc[mask, 'OBO Description'] = candidate.get('enhanced_description') or candidate.get('original_description', '')
    if candidate.get('uom') and not str(result.loc[mask, 'Unit (review only)'].iloc[0] or '').strip():
        result.loc[mask, 'Unit (review only)'] = candidate['uom']
    result.loc[mask, 'Status'] = 'Needs review'
    return result


def validate_review(df, choices):
    errors = []
    for _, row in df.iterrows():
        if row['Status'] != 'Approved':
            continue
        rid = row['Requirement ID']
        no = str(row['Article No']).strip()
        if no not in choices.get(rid, {}):
            errors.append(f'{rid}: article not in validated candidate list')
        elif choices[rid][no].get('catalogue_verified') is False:
            errors.append(f'{rid}: article not verified in catalogue')
        qty = pd.to_numeric(row['Total Quantity'], errors='coerce')
        if pd.isna(qty) or qty <= 0:
            errors.append(f'{rid}: positive quantity required')
        import json
        try:
            extras = json.loads(row.get('Additional Components', '[]') or '[]')
            for extra in extras:
                if extra.get('included'):
                    if str(extra.get('article_number')) not in choices.get(rid, {}):
                        errors.append(f'{rid}: additional component not in candidate list')
                    if float(extra.get('quantity') or 0) <= 0:
                        errors.append(f'{rid}: additional component requires positive quantity')
        except (ValueError, TypeError):
            errors.append(f'{rid}: invalid additional component data')
    return errors
