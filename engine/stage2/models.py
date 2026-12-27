from pydantic import BaseModel, ConfigDict
from typing import Literal

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

class SelectedPart(StrictModel):
    article_number: str
    role: str
    quantity_per_assembly: float | None
    piece_length_mm: float | None
    supply_evidence: str | None

class SystemContext(StrictModel):
    system_id: str
    system_family: str
    selected_series: list[str]
    straight_requirement_ids: list[str]
    selected_finish: str | None
    compatibility_notes: list[str]

class RequirementSelection(StrictModel):
    requirement_id: str
    selection_stage: Literal[1, 2, 3, 4]
    system_id: str | None
    solution_type: Literal["direct_match", "alternative_proposal", "assembly_proposal", "unresolved"]
    parts: list[SelectedPart]
    review_candidates: list[str]
    technical_alternative_article_number: str | None = None
    commercial_preferred_article_number: str | None = None
    commercial_preference_reason: str | None = None
    straight_connectors: list[SelectedPart]
    assembly_source: Literal["none", "historical_template", "engineer_approved_template", "provisional_llm"]
    assembly_template_id: str | None
    assembly_approval: Literal["not_applicable", "provisional", "engineer_approved"]
    selection_reason: str
    deviations: list[str]
    review_questions: list[str]

class Stage2Selections(StrictModel):
    systems: list[SystemContext]
    matches: list[RequirementSelection]
