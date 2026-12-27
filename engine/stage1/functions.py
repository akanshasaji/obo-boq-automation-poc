import json, hashlib, time, re
from pathlib import Path
from collections import Counter
import openpyxl
import pandas as pd
from openai import OpenAI

from .constants import MAX_SNAPSHOT_CHARS, MODEL, OUTPUT_DIR, SYSTEM_PROMPT
from .models import ScopeStatus, Stage1Output

def read_workbook(path: Path) -> dict:
    path = Path(path)
    formula_book = openpyxl.load_workbook(path, data_only=False)
    value_book = openpyxl.load_workbook(path, data_only=True)
    sheets = []
    try:
        for sheet in formula_book:
            rows = []
            for row in sheet:
                cells = []
                for cell in row:
                    if cell.value is None:
                        continue
                    item = {"ref": f"{sheet.title}!{cell.coordinate}", "value": str(cell.value)}
                    if cell.data_type == "f":
                        cached = value_book[sheet.title][cell.coordinate].value
                        item["cached_value"] = None if cached is None else str(cached)
                    if cell.font.bold:
                        item["bold"] = True
                    if cell.fill.patternType == "solid":
                        item["fill"] = str(cell.fill.fgColor)
                    cells.append(item)
                if cells:
                    rows.append({"row": row[0].row, "cells": cells})
            sheets.append({"name": sheet.title,
                           "dimensions": [sheet.max_row, sheet.max_column],
                           "merged_ranges": [str(m) for m in sheet.merged_cells.ranges],
                           "rows": rows})
    finally:
        formula_book.close()
        value_book.close()
    return {"workbook": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "sheets": sheets}

def extract_requirements(snapshot: dict, model: str = MODEL) -> tuple[Stage1Output, dict]:
    payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    if len(payload) > MAX_SNAPSHOT_CHARS:
        raise ValueError("Workbook too large for single-pass extraction; source not truncated.")
    client = OpenAI(timeout=200, max_retries=0)
    started = time.perf_counter()
    response = client.responses.parse(
        model=model,
        instructions=SYSTEM_PROMPT,
        input="Interpret this complete workbook snapshot:\n" + payload,
        text_format=Stage1Output,
    )
    if response.output_parsed is None:
        raise RuntimeError(f"No parsed extraction returned (status={response.status}).")
    usage = response.usage
    metrics = {"elapsed_seconds": round(time.perf_counter() - started, 1),
               "model": model,
               "input_tokens": getattr(usage, "input_tokens", None),
               "output_tokens": getattr(usage, "output_tokens", None)}
    return response.output_parsed, metrics

def validate_extraction(snapshot: dict, extraction: Stage1Output) -> pd.DataFrame:
    issues = []
    def flag(code, record, detail):
        issues.append({"code": code, "record": record, "detail": str(detail)})

    source = {cell["ref"]: cell["value"] for sheet in snapshot["sheets"]
              for row in sheet["rows"] for cell in row["cells"]}
    candidates = {c.candidate_id: c for c in extraction.candidates}
    if extraction.workbook != snapshot["workbook"]:
        flag("WORKBOOK_MISMATCH", "root", extraction.workbook)
    for label, ids in [("CANDIDATE", [c.candidate_id for c in extraction.candidates]),
                       ("REQUIREMENT", [r.requirement_id for r in extraction.requirements])]:
        for key, count in Counter(ids).items():
            if count > 1:
                flag("DUPLICATE_" + label, key, count)

    def check_refs(refs, record):
        for ref in refs:
            if ref not in source:
                flag("INVALID_SOURCE", record, ref)

    for candidate in extraction.candidates:
        check_refs(candidate.source_cells, candidate.candidate_id)
        if not candidate.source_cells:
            flag("NO_SOURCE", candidate.candidate_id, "No source cells")
        if not candidate.source_rows:
            flag("NO_ROWS", candidate.candidate_id, "No source rows")
        for ref in candidate.source_cells:
            if ref not in source:
                continue
            sheet, coordinate = ref.rsplit("!", 1)
            row_num = int("".join(ch for ch in coordinate if ch.isdigit()))
            if sheet != candidate.source_sheet or row_num not in candidate.source_rows:
                flag("SOURCE_LOCATION_MISMATCH", candidate.candidate_id, ref)
        linked = [r for r in extraction.requirements if r.candidate_id == candidate.candidate_id]
        if candidate.scope_status == ScopeStatus.IN_SCOPE and len(linked) != 1:
            flag("REQUIREMENT_COUNT", candidate.candidate_id, len(linked))
        if candidate.scope_status != ScopeStatus.IN_SCOPE and linked:
            flag("OUT_OF_SCOPE_REQUIREMENT", candidate.candidate_id, candidate.scope_status.value)

    expected_uncertain = {c.candidate_id for c in extraction.candidates
                          if c.scope_status == ScopeStatus.UNCERTAIN}
    if set(extraction.uncertain_candidate_ids) != expected_uncertain:
        flag("UNCERTAIN_IDS_MISMATCH", "root", sorted(expected_uncertain))

    for req in extraction.requirements:
        candidate = candidates.get(req.candidate_id)
        if candidate is None:
            flag("BROKEN_LINK", req.requirement_id, req.candidate_id)
        elif (req.source_sheet != candidate.source_sheet or
              req.source_rows != candidate.source_rows):
            flag("REQUIREMENT_SOURCE_MISMATCH", req.requirement_id, req.candidate_id)
        for attr in req.attribute_sources:
            check_refs(attr.source_cells, req.requirement_id)
        if req.finish.evidence:
            check_refs(req.finish.evidence.source_cells, req.requirement_id)
        for quantity in req.quantities:
            check_refs(quantity.source_cells, req.requirement_id)
            if not quantity.source_cells:
                flag("QUANTITY_WITHOUT_SOURCE", req.requirement_id, quantity.value)
            else:
                # Numeric tokens can appear inside descriptions, not only in standalone cells.
                token = re.compile(r"(?<![\d.])" + re.escape(f"{quantity.value:g}") + r"(?![\d.])")
                if not any(token.search(source.get(ref, "").replace(",", ""))
                           for ref in quantity.source_cells):
                    flag("QUANTITY_NOT_FOUND_IN_SOURCE", req.requirement_id, quantity.value)
    return pd.DataFrame(issues, columns=["code", "record", "detail"])

def display_extraction(extraction: Stage1Output, validation: pd.DataFrame) -> None:
    counts = Counter(c.scope_status.value for c in extraction.candidates)
    print(f"Candidates: {len(extraction.candidates)} | In scope: {counts['in_scope']} | "
          f"Out of scope: {counts['out_of_scope']} | Uncertain: {counts['uncertain']}")
    print(f"Requirements: {len(extraction.requirements)} | Structural issues: {len(validation)}")
    display(pd.DataFrame([{"candidate": c.candidate_id, "sheet": c.source_sheet,
                           "rows": ",".join(map(str, c.source_rows)),
                           "scope": c.scope_status.value, "item": c.customer_item_number}
                          for c in extraction.candidates]))
    display(pd.DataFrame([{"requirement": r.requirement_id, "candidate": r.candidate_id,
                           "family": r.system_family.value,
                           "component": r.specifications.component_type,
                           "finish": r.finish.surface_finish.value,
                           "quantity": "; ".join(f"{q.value:g} {q.unit}" for q in r.quantities),
                           "schedule_ref": r.customer_schedule_reference,
                           "installation_notes": len(r.installation_notes),
                           "review": r.review_required}
                          for r in extraction.requirements]))
    if len(validation):
        display(validation)
    if extraction.unresolved_sections:
        print("Unresolved sections:")
        for issue in extraction.unresolved_sections:
            print("-", issue)

def export_extraction(extraction: Stage1Output, validation: pd.DataFrame,
                      output_dir: Path = OUTPUT_DIR) -> dict[str, Path]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(extraction.workbook).stem.replace(" ", "_")
    paths = {name: output_dir / f"{stem}_{name}.json"
             for name in ("requirements", "ledger", "validation")}
    data = {
        "requirements": [r.model_dump(mode="json") for r in extraction.requirements],
        "ledger": [c.model_dump(mode="json") for c in extraction.candidates],
        "validation": {"issues": validation.to_dict("records"),
                       "uncertain_candidate_ids": extraction.uncertain_candidate_ids,
                       "unresolved_sections": extraction.unresolved_sections,
                       "note": "Structural checks only; semantic completeness needs reviewed expectations."},
    }
    for name, path in paths.items():
        path.write_text(json.dumps(data[name], indent=2, ensure_ascii=False), encoding="utf-8")
    return paths
