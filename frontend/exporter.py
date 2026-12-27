"""Export approved technical BOQ rows using the original OBO workbook styles."""
from __future__ import annotations
import json
import warnings
from copy import copy
from io import BytesIO
from pathlib import Path
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

HEADERS = ('S.No', 'Customer Specification', 'Article type', 'Art No', 'OBO Description ', 'Total\nQuantity')


def _extras(value):
    if isinstance(value, list):
        return value
    if not isinstance(value, str) or not value.strip():
        return []
    try:
        result = json.loads(value)
        return result if isinstance(result, list) else []
    except ValueError:
        return []


def _export_rows(review):
    rows = []
    for _, r in review.iterrows():
        if r['Status'] != 'Approved':
            continue
        unit = str(r.get('Unit (review only)') or '').strip()
        quantity = float(r['Total Quantity'])
        formatted = f"{quantity:g} {unit}" if unit else quantity
        rows.append((r['Customer Specification'], r['Article type'], str(r['Article No']), r['OBO Description'], formatted))
        for item in _extras(r.get('Additional Components', '')):
            if not item.get('included'):
                continue
            quantity = float(item['quantity'])
            if quantity <= 0:
                raise ValueError('Additional component quantities must be positive')
            unit = str(item.get('unit') or '').strip()
            formatted = f'{quantity:g} {unit}' if unit else quantity
            rows.append((r['Customer Specification'], item['article_type'], str(item['article_number']), item['description'], formatted))
    return rows


def create_workbook(review, project_name, template_path, include_unapproved=False):
    if not str(project_name).strip():
        raise ValueError('Project name is required')
    if include_unapproved:
        raise ValueError('Unapproved lines cannot be exported')
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        wb = load_workbook(Path(template_path))
    for sheet in ('Cover Sheet', 'BOQ', 'G T&C'):
        if sheet not in wb:
            raise ValueError(f'Missing template sheet: {sheet}')
    cover = wb['Cover Sheet']
    cover['E10'] = str(project_name).strip()
    cover['E15'] = None  # Clear the template customer's name/address; never invent an address.
    cover['E12'] = None  # Clear stale customer-specific offer reference.
    # Remove old price-specific claims on the cover without altering their styles.
    cover['E36'] = None
    cover['E37'] = None
    cover['E45'] = None
    ws = wb['BOQ']
    # Keep the actual BOQ sheet (and its original header typography and orange fill).
    # Delete legacy price-only merged cells and original rows below the header.
    for merged in list(ws.merged_cells.ranges):
        if merged.min_row >= 7:
            ws.unmerge_cells(str(merged))
    if ws.max_row >= 7:
        ws.delete_rows(7, ws.max_row - 6)
    for row in ws.iter_rows(min_row=1, max_row=5, min_col=1, max_col=11):
        for cell in row:
            if cell.coordinate == 'E5':
                cell.value = None  # Remove stale price disclaimer.
    for col in range(7, 12):
        letter = get_column_letter(col)
        ws.column_dimensions[letter].hidden = True
        ws.cell(6, col).value = None
    for col, heading in enumerate(HEADERS, 1):
        ws.cell(6, col).value = heading
    template_styles = [copy(wb['BOQ'].cell(6, col)._style) for col in range(1, 7)]
    # Existing row 8 in the template is the original styled body-row reference.
    # Its style IDs are retained in the workbook even after deleting old rows.
    from openpyxl.styles import Alignment
    # Original template style IDs: A/C/D/F=67, B=81, E=68.
    body_style_ids = [67, 81, 67, 67, 68, 67]
    data_rows = _export_rows(review)
    for row_no, data in enumerate(data_rows, start=7):
        values = (row_no - 6, *data)
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row_no, col, value)
            style_id = body_style_ids[col - 1]
            if style_id < len(wb._cell_styles):
                cell._style = copy(wb._cell_styles[style_id])
            cell.alignment = copy(cell.alignment)
            cell.alignment = Alignment(horizontal=cell.alignment.horizontal, vertical='top', wrap_text=True)
        ws.row_dimensions[row_no].height = 56
    ws.row_dimensions[6].height = 34
    ws.column_dimensions['A'].width = 8
    ws.column_dimensions['B'].width = 66
    ws.column_dimensions['C'].width = 25
    ws.column_dimensions['D'].width = 18
    ws.column_dimensions['E'].width = 75
    ws.column_dimensions['F'].width = 19
    ws.freeze_panes = 'C7'
    ws.print_title_rows = '6:6'
    ws.print_area = f'A6:F{max(7, 6 + len(data_rows))}'
    ws.sheet_view.showGridLines = False
    for sheet in ('Inputs', 'Sheet1'):
        if sheet in wb:
            wb[sheet].sheet_state = 'hidden'
    wb.active = wb.sheetnames.index('BOQ')
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue(), [str(w.message) for w in caught]
