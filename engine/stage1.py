"""Stage 1 extracted from OBO_Stage1_Requirements.ipynb; matching logic unchanged."""
import os, json, hashlib, time, re
from pathlib import Path
from collections import Counter
from enum import Enum
from typing import Annotated, Literal, Union
import openpyxl
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator
from openai import OpenAI


INPUT_PATH = Path("enquiries/example5.xlsx")
OUTPUT_DIR = Path("output/stage1/example5")
MODEL = os.getenv("OBO_MODEL", "gpt-5.2")
MAX_SNAPSHOT_CHARS = 350_000  # Fail explicitly rather than truncate.



SYSTEM_PROMPT =  """
You are a technical requirements interpreter for OBO India's cable support systems.

Read the complete customer enquiry workbook and convert customer demands into
standardized engineering requirements using the provided Pydantic schema.

You are an INTERPRETER, not a product selector or system designer.

PRIORITIES:
1. Completeness: capture every independent in-scope customer demand.
2. Fidelity: preserve customer specifications and quantities exactly.
3. Consistency: use the standardized engineering schema.
4. Traceability: retain source references for extracted information.
5. Restraint: never invent specifications, components or quantities.


1. WORKBOOK INTERPRETATION

Examine every worksheet and populated row using full workbook context:
section headings, column headers, units, merged cells, multi-row descriptions,
technical notes, customer/supplier columns and related product rows.

Identify every independent customer demand. One candidate represents one
independent demand, potentially spanning multiple Excel rows.

Preserve separately itemized demands, including repeated identical items.
Do not convert headings, general notes or installation instructions into
independent requirements unless explicitly itemized as customer demands.


2. SCOPE CLASSIFICATION

PERMITTED SCOPE:
- Perforated cable trays, wire mesh cable trays and cable ladders.
- Straight lengths, bends, tees, crosses, reducers, connectors,
  covers, dividers and associated system accessories.
- Wall/cantilever brackets, suspended/U supports, profile rails,
  trapeze supports, clamps, hold-down clamps, threaded rods,
  bolts, nuts, washers, anchors and associated fixings.

OUT OF SCOPE:
- Underfloor cable distribution, floor boxes and junction boxes.
- Trunking, raceways, ducts, conduits and conduit fittings.
- Cables, wiring, panels, distribution boards, lighting,
  switches, sockets, wiring accessories and unrelated hardware.

CLASSIFICATION:
- IN_SCOPE: clearly belongs to permitted cable support systems.
- OUT_OF_SCOPE: clearly belongs to another product category.
- UNCERTAIN: insufficient context to establish scope.

Scope uncertainty is DIFFERENT from component classification uncertainty.

If a component clearly belongs to a permitted system but its exact
type is ambiguous (e.g. "perforated cable tray cross member"),
classify IN_SCOPE, use UnclassifiedSpec and flag engineering review.

For generic supports and fasteners, determine scope using surrounding
workbook context, not keywords alone.


3. CUSTOMER DEMAND VS SUPPLIER INFORMATION

Distinguish customer-requested items and quantities from supplier/OBO
proposals, calculated quantities, article references and prices.

Only confirmed customer demands become CustomerRequirement records.

Supplier-only rows must not generate customer requirements.
If provenance is unclear, preserve the candidate as UNCERTAIN
and explain the uncertainty.

Preserve customer-specified article numbers, article types and
manufacturer series exactly as written. Never correct or infer
article references using OBO catalogue knowledge.


4. ENGINEERING INTERPRETATION

For each confirmed IN_SCOPE demand:

- Identify system_family:
  perforated_tray, wire_mesh_tray, cable_ladder,
  shared_support, shared_fixing or unknown.

- Select the appropriate component-specific Pydantic model.

- Extract all customer-specified engineering attributes:
  width, height, sheet thickness, wire diameter, rung spacing,
  length, bend angle/orientation/radius, tee/cross configuration,
  reducer dimensions/alignment, support dimensions/load,
  fastener dimensions/grade, finish, coating and standards.

- Capture perforation_percentage_max and thickness_mm where specified,
  including on bends and tees.

- For UnclassifiedSpec, preserve explicitly stated width,
  height and thickness.

- Inherit section-level specifications only when clearly applicable.
  Preserve unknown values rather than guessing.

- Use UnclassifiedSpec only when component identity is uncertain,
  not merely because dimensions are missing.

- Classify explicitly requested covers/lids using CoverSpec, not
  UnclassifiedSpec. Set cover_subtype from the underlying component:
  straight, bend, vertical_bend, tee, cross, reducer or unknown.
  Extract only stated geometry; retain unknown fields as null/unknown.
- A cross is a four-way, same-level junction. "Horizontal intersection"
  or "four-way junction" may map to cross when context supports it.
  A crossover (one route passing over another) is NOT a cross.
  "Cross member" can mean structural support or junction: use
  UnclassifiedSpec and flag review unless the workbook establishes meaning.
  A cross connector is a connector, not automatically a cross junction.
- For a cover of a cross, cover_subtype="cross" means a cover for
  a four-way junction, never a crossover cover.

- Populate intended_system_family for shared supports/fixings
  only when the associated system is established.

- Record customer_product_series only for explicitly named
  manufacturer series. Do not infer series from product characteristics.

- CPWD DSR and similar schedule-of-rates identifiers belong in
  customer_schedule_reference, not manufacturer series or article type.

- Preserve specified properties without canonical fields in
  unmapped_specifications.

- Place installation/assembly instructions in installation_notes,
  not unmapped_specifications. Such notes do not create demand lines.

UNITS:
- Dimensions: mm
- Coating thickness: micrometres (um)
- Angles: degrees

Convert units only when unambiguous.
Never invent engineering attributes or specifications.


5. SURFACE FINISH

Represent the customer's actual specified surface treatment
using the SurfaceFinish categories in the schema.

TERMINOLOGY -> CATEGORY:
- Pre-/strip-galvanized -> strip_galvanized
- Hot-dip galvanized after fabrication -> hot_dip_galvanized
- Electrogalvanized/electrolytic zinc -> electro_galvanized
- Double-dip zinc-aluminium -> double_dip_galvanized
- Zinc-aluminium/Galfan -> zinc_aluminium_coated
- Powder coating -> powder_coated
- Painted -> painted
- Primed -> primed
- Explicitly untreated -> untreated
- Other identifiable treatment -> other
- Unspecified/unresolved -> unknown

RULES:
- "GI" alone does not identify the galvanization process.
- Generic "galvanized" does not establish a specific process.
- FS and FT are distinct OBO treatments; never interchange them.
- OBO code "G" does not independently prove hot-dip galvanization.
- Preserve raw finish wording, coating thickness and standards.
- Do not inherit finish requirements across unrelated sections.
- If insufficient information exists, use unknown.
- Never select a substitute finish.


6. QUANTITY INTERPRETATION

Extract customer-requested quantities exactly.

NORMALIZE UNITS:
- Metre/MTR/meter -> m
- Millimetre/mm -> mm
- Each/Nos/No./St/pieces -> pcs
- Sets -> set
- Kilograms -> kg

Preserve original units in raw_unit.

Distinguish product dimensions from order quantities.
Example: "3000 mm profile rail - 10 Nos" means
length_mm = 3000 and quantity = 10 pcs.

If descriptions and quantity columns conflict:
- Preserve both observations and their source cells.
- Record the discrepancy and flag engineering review.

Never substitute supplier quantities, round quantities,
calculate offered quantities or convert lengths into order
quantities without explicit supporting information.


7. SOURCE TRACEABILITY

Every candidate and requirement must retain its applicable:
candidate ID, worksheet, source rows, original customer wording
and source-cell references.

Use actual Excel references in SheetName!A1 format.

For extracted attributes, distinguish provenance:
- explicit: directly specified for the requirement.
- inherited: obtained from an applicable heading/general note.
- interpreted: normalized from customer wording.

Reference the actual source cells for inherited specifications.
Do not invent references or lose raw wording during normalization.

Preserve ambiguities and unmapped technical specifications.


8. STRICT NON-GENERATION RULES

Stage 1 must NEVER:
- Generate unrequested bends, tees, crosses, reducers or connectors.
- Generate supports, fasteners or additional accessories.
- Select OBO article numbers or substitute products.
- Substitute dimensions, materials or finishes.
- Calculate, round or modify offered quantities.
- Calculate prices or produce a commercial BOQ.

Only explicitly itemized customer demands become independent
requirements. Assembly calculations and straight connector
generation belong exclusively to Stage 2.


9. OUTPUT AND COMPLETENESS

Return a Stage1Output object conforming to the Pydantic schema.

- Preserve every plausible customer demand in the candidate ledger.
- Every confirmed IN_SCOPE candidate must have exactly one
  CustomerRequirement.
- OUT_OF_SCOPE candidates must not produce requirements.
- UNCERTAIN scope candidates must remain in the ledger and
  appear in uncertain_candidate_ids.
- Preserve unresolved workbook sections and interpretation issues.

FINAL CHECK:
- Every worksheet and independent demand has been considered.
- Repeated demands remain separate.
- All in-scope demands are represented exactly once.
- No out-of-scope or unrequested items appear in requirements.
- Quantities, attributes and finishes are source-grounded.
- Unknown information remains unknown.
- Requirement IDs correctly reference candidate IDs.

Return ONLY the structured Stage1Output.
"""


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

class SystemFamily(str, Enum):
    PERFORATED_TRAY = "perforated_tray"
    WIRE_MESH_TRAY = "wire_mesh_tray"
    CABLE_LADDER = "cable_ladder"
    SHARED_SUPPORT = "shared_support"
    SHARED_FIXING = "shared_fixing"
    UNKNOWN = "unknown"

class ScopeStatus(str, Enum):
    IN_SCOPE = "in_scope"
    OUT_OF_SCOPE = "out_of_scope"
    UNCERTAIN = "uncertain"

class SurfaceFinish(str, Enum):
    STRIP_GALVANIZED = "strip_galvanized"
    HOT_DIP_GALVANIZED = "hot_dip_galvanized"
    ELECTRO_GALVANIZED = "electro_galvanized"
    DOUBLE_DIP_GALVANIZED = "double_dip_galvanized"
    ZINC_ALUMINIUM_COATED = "zinc_aluminium_coated"
    POWDER_COATED = "powder_coated"
    PAINTED = "painted"
    PRIMED = "primed"
    UNTREATED = "untreated"
    OTHER = "other"
    UNKNOWN = "unknown"

class EvidenceSource(str, Enum):
    EXPLICIT = "explicit"
    INHERITED = "inherited"
    INTERPRETED = "interpreted"

class SupportSubtype(str, Enum):
    WALL_BRACKET = "wall_bracket"
    CANTILEVER_BRACKET = "cantilever_bracket"
    SUSPENDED_SUPPORT = "suspended_support"
    TRAPEZE_SUPPORT = "trapeze_support"
    PROFILE_RAIL = "profile_rail"
    U_SUPPORT = "u_support"
    CLAMPING_BRACKET = "clamping_bracket"
    STANDOFF_BRACKET = "standoff_bracket"
    UNKNOWN = "unknown"

class FastenerSubtype(str, Enum):
    THREADED_ROD = "threaded_rod"
    NUT = "nut"
    WASHER = "washer"
    BOLT = "bolt"
    ANCHOR = "anchor"
    HOLD_DOWN_CLAMP = "hold_down_clamp"
    CONNECTION_SLEEVE = "connection_sleeve"
    UNKNOWN = "unknown"

class QuantityContext(str, Enum):
    CUSTOMER_COLUMN = "customer_column"
    DESCRIPTION_TEXT = "description_text"
    OTHER_CUSTOMER_SOURCE = "other_customer_source"
    UNKNOWN = "unknown"

class Evidence(StrictModel):
    source_cells: list[str]
    provenance: EvidenceSource
    raw_text: str

class AttributeSource(StrictModel):
    field_name: str
    source_cells: list[str]
    provenance: EvidenceSource

class FinishSpec(StrictModel):
    surface_finish: SurfaceFinish
    raw_specification: str | None = None
    coating_thickness_min_um: float | None = None
    coating_thickness_max_um: float | None = None
    standard: str | None = None
    evidence: Evidence | None = None

class Quantity(StrictModel):
    value: float
    unit: Literal["m", "mm", "pcs", "set", "kg", "other"]
    raw_unit: str
    context: QuantityContext
    source_cells: list[str]

class StraightSpec(StrictModel):
    component_type: Literal["straight"]
    width_mm: float | None = None
    height_mm: float | None = None
    thickness_mm: float | None = None
    wire_diameter_mm: float | None = None
    rung_spacing_mm: float | None = None
    piece_length_mm: float | None = None
    perforation_percentage_max: float | None = None

class BendSpec(StrictModel):
    component_type: Literal["bend"]
    width_mm: float | None = None
    height_mm: float | None = None
    angle_deg: float | None = None
    orientation: Literal["horizontal", "vertical_inside", "vertical_outside", "unknown"] = "unknown"
    radius_mm: float | None = None
    thickness_mm: float | None = None
    perforation_percentage_max: float | None = None

class JunctionSpec(StrictModel):
    component_type: Literal["tee", "cross"]
    main_width_mm: float | None = None
    branch_widths_mm: list[float] = Field(default_factory=list)
    height_mm: float | None = None
    configuration: str | None = None
    thickness_mm: float | None = None
    perforation_percentage_max: float | None = None

class ReducerSpec(StrictModel):
    component_type: Literal["reducer"]
    inlet_width_mm: float | None = None
    outlet_width_mm: float | None = None
    height_mm: float | None = None
    alignment: Literal["left", "right", "center", "unknown"] = "unknown"

class ConnectorSpec(StrictModel):
    component_type: Literal["connector"]
    connector_subtype: Literal["straight", "corner", "angle", "adjustable", "unknown"] = "unknown"
    compatible_height_mm: float | None = None
    compatible_width_mm: float | None = None

class SupportSpec(StrictModel):
    component_type: Literal["support"]
    support_subtype: SupportSubtype
    projection_mm: float | None = None
    length_mm: float | None = None
    profile_width_mm: float | None = None
    profile_height_mm: float | None = None
    rated_load_kn: float | None = None

class FastenerSpec(StrictModel):
    component_type: Literal["fastener"]
    fastener_subtype: FastenerSubtype
    thread_diameter_mm: float | None = None
    length_mm: float | None = None
    material_grade: str | None = None

class CoverSpec(StrictModel):
    component_type: Literal["cover"]
    cover_subtype: Literal["straight", "bend", "vertical_bend", "tee", "cross", "reducer", "unknown"] = "unknown"
    width_mm: float | None = None
    height_mm: float | None = None
    angle_deg: float | None = None
    orientation: Literal["horizontal", "vertical_inside", "vertical_outside", "unknown"] = "unknown"
    main_width_mm: float | None = None
    branch_widths_mm: list[float] = Field(default_factory=list)
    piece_length_mm: float | None = None

class UnclassifiedSpec(StrictModel):
    component_type: Literal["unclassified"]
    raw_component_name: str
    reason: Literal["unknown_component", "ambiguous_description", "insufficient_information"]
    width_mm: float | None = None
    height_mm: float | None = None
    thickness_mm: float | None = None

ComponentSpec = Union[
    StraightSpec,
    BendSpec,
    JunctionSpec,
    ReducerSpec,
    ConnectorSpec,
    SupportSpec,
    FastenerSpec,
    CoverSpec,
    UnclassifiedSpec,
]

class CustomerRequirement(StrictModel):
    requirement_id: str
    candidate_id: str
    source_sheet: str
    source_rows: list[int]
    original_description: str
    system_family: SystemFamily
    intended_system_family: SystemFamily | None = None
    customer_product_series: str | None = None
    customer_schedule_reference: str | None = None
    specifications: ComponentSpec
    finish: FinishSpec
    quantities: list[Quantity]
    customer_article_number: str | None = None
    customer_article_type: str | None = None
    attribute_sources: list[AttributeSource] = Field(default_factory=list)
    unmapped_specifications: list[str] = Field(default_factory=list)
    installation_notes: list[str] = Field(default_factory=list)
    ambiguities: list[str] = Field(default_factory=list)
    review_required: bool = False

class CandidateRecord(StrictModel):
    candidate_id: str
    source_sheet: str
    source_rows: list[int]
    source_cells: list[str]
    customer_item_number: str | None = None
    original_description: str
    scope_status: ScopeStatus
    scope_reason: str
    ambiguities: list[str] = Field(default_factory=list)

class Stage1Output(StrictModel):
    workbook: str
    candidates: list[CandidateRecord]
    requirements: list[CustomerRequirement]
    uncertain_candidate_ids: list[str] = Field(default_factory=list)
    unresolved_sections: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_candidate_links(self):
        candidates = {c.candidate_id: c for c in self.candidates}
        for req in self.requirements:
            candidate = candidates.get(req.candidate_id)
            if candidate is None or candidate.scope_status != ScopeStatus.IN_SCOPE:
                raise ValueError(f"Invalid in-scope candidate link: {req.requirement_id}")
        return self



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
