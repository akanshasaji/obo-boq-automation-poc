"""Minimal orchestration of the unchanged Stage 1 and Stage 2 functions."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from . import stage1, stage2

Progress = Callable[[str], None]


def run_pipeline(
    enquiry_path: str | Path,
    index_path: str | Path,
    output_dir: str | Path,
    *,
    assembly_library_path: str | Path | None = None,
    quantity_policy_path: str | Path | None = None,
    progress: Progress | None = None,
) -> dict:
    """Run one enquiry end-to-end; outputs are isolated under output_dir."""
    enquiry_path = Path(enquiry_path)
    index_path = Path(index_path)
    output_dir = Path(output_dir)
    if not enquiry_path.is_file():
        raise FileNotFoundError(f"Enquiry missing: {enquiry_path}")
    if not index_path.is_file():
        raise FileNotFoundError(f"Article index missing: {index_path}")
    output_dir.mkdir(parents=True, exist_ok=True)

    def report(message: str) -> None:
        if progress:
            progress(message)

    report("Stage 1: Reading enquiry")
    snapshot = stage1.read_workbook(enquiry_path)
    report("Stage 1: Extracting requirements via OpenAI")
    extraction, metrics = stage1.extract_requirements(snapshot)
    report("Stage 1: Validating and exporting")
    validation = stage1.validate_extraction(snapshot, extraction)
    stage1_paths = stage1.export_extraction(extraction, validation, output_dir / "stage1")
    requirements = [r.model_dump(mode="json") for r in extraction.requirements]
    if not requirements:
        raise ValueError("Stage 1 returned no requirements; review extraction before matching")

    report("Stage 2: Loading article index")
    index = stage2.load_article_index(index_path)
    assembly_library = (stage2.load_assembly_library(Path(assembly_library_path))
                        if assembly_library_path is not None else [])
    quantity_policies = (stage2.load_quantity_policies(Path(quantity_policy_path))
                         if quantity_policy_path is not None else {})
    report("Stage 2: Retrieving candidate articles via OpenAI embeddings")
    shortlists = stage2.retrieve_candidates(requirements, index, top_k=stage2.TOP_K,
                                            assembly_library=assembly_library)
    report("Stage 2: Matching requirements via OpenAI")
    matches = stage2.match_requirements(requirements, shortlists)
    report("Stage 2: Verifying article identities")
    verified = stage2.verify_articles(matches, index, shortlists, requirements)
    report("Stage 2: Reconciling quantities")
    offer = stage2.calculate_quantities(verified, requirements, quantity_policies)
    report("Saving Stage 2 review files")
    stage2.export_matches(offer, output_dir / "stage2", systems=[s.model_dump(mode="json") for s in matches.systems],
                          shortlists=shortlists)
    (output_dir / "stage1_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    report("Complete")
    return {"snapshot": snapshot, "extraction": extraction, "validation": validation,
            "metrics": metrics, "requirements": requirements, "shortlists": shortlists,
            "matches": matches, "verified": verified, "offer": offer,
            "stage1_paths": stage1_paths, "output_dir": output_dir}
