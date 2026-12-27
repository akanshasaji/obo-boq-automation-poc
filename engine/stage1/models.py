from enum import Enum
from typing import Literal, Union
from pydantic import BaseModel, ConfigDict, Field, model_validator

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
