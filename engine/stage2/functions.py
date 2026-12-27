import json
import math
import re
from collections import defaultdict
from pathlib import Path
import numpy as np
from openai import OpenAI

from .constants import EMBEDDING_BATCH_SIZE, FINISH_CODES, FINISH_LABELS, MAIN_FAMILIES, MODEL, OFFER_PREFERENCES, SYSTEM_PROMPT
from .models import Stage2Selections

def get_client():
    return OpenAI(timeout=120, max_retries=1)

def read_requirements(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data if isinstance(data, list) else data["requirements"]
    ids = [r["requirement_id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate requirement IDs")
    return rows

def article_search_text(article: dict) -> str:
    description = article["enhanced_description"] or article["original_description"]
    return f'{article["article_type"]}. {description}'

def load_article_index(path: Path) -> dict:
    with np.load(path, allow_pickle=False) as data:
        articles = json.loads(str(data["articles_json"].item()))
        vectors = data["embeddings"].astype(np.float32)
        model = str(data["model"].item())
    if len(articles) != len(vectors):
        raise ValueError("Article/index length mismatch")
    vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
    return {"articles": articles, "vectors": vectors, "embedding_model": model}

def classify_subtype(raw: str, typ: str, function: str) -> str:
    if function == "fastener":
        for name, pattern in [("threaded_rod", r"threaded rod"), ("nut", r"\bnut\b|hexagonal nut"),
                              ("washer", r"washer"), ("anchor", r"anchor|drop.in"),
                              ("bolt", r"bolt|screw")]:
            if re.search(pattern, raw): return name
    if function == "support":
        for name, pattern in [("profile_rail", r"profile rail"), ("hold_down_clamp", r"hold.down|wall fastening|mesh.*clamp|clamping piece"),
                              ("bracket", r"bracket"), ("support", r"support")]:
            if re.search(pattern, raw): return name
    if function == "connector":
        if re.search(r"straight|joint connector|splice", raw): return "straight"
        if re.search(r"corner|angle", raw): return "angle"
        if re.search(r"adjustable|articulated", raw): return "adjustable"
    return "unknown"

def requirement_subtype(req: dict) -> str:
    spec = req.get("specifications") or {}
    desc = str(req.get("original_description") or "").lower()
    function = requirement_function(req)
    if function == "connector": return spec.get("connector_subtype") or "unknown"
    return classify_subtype(desc, "", function)

def dimensions_for_ranking(article: dict, function: str) -> dict:
    # Conservative: use explicit labeled measurements and known mesh type syntax only.
    text = article_search_text(article)
    values = {}
    for key, patterns in {
        "width_mm": [r"(?:width|\bW)\s*[:=]\s*(\d+(?:\.\d+)?)\s*mm", r"(\d+(?:\.\d+)?)\s*mm\s*\(W\)"],
        "height_mm": [r"(?:height|side height)\s*[:=]\s*(\d+(?:\.\d+)?)\s*mm", r"(\d+(?:\.\d+)?)\s*mm\s*\(H\)"],
        "thickness_mm": [r"(?:thickness|metal thickness)\s*[:=]\s*(\d+(?:\.\d+)?)\s*mm", r"(\d+(?:\.\d+)?)\s*mm\s*\(T\)"],
    }.items():
        for pat in patterns:
            m = re.search(pat, text, re.I)
            if m:
                values[key] = float(m.group(1)); break
    if function == "straight" and not {"width_mm", "height_mm"}.issubset(values):
        m = re.match(r"^(?:S?GR)\s+(55|105)\s+(\d{2,3})\b", article.get("article_type", ""), re.I)
        if m:
            values.setdefault("height_mm", float(m.group(1)))
            values.setdefault("width_mm", float(m.group(2)))
    # GKS 100H accessories encode width in their *documented series* suffix.
    # This is deliberately limited to the GKS 100H series and is not a general
    # assumption that every OBO article code encodes its dimensions.
    if function in {"bend", "tee", "cross", "bend_cover", "tee_cover", "cross_cover"}:
        typ = str(article.get("article_type") or "").upper()
        patterns = (
            r"^GKSB\s+90\s+(1(?:15|30|45|60))\b",
            r"^GKSBV\s+90(1(?:15|30|45|60))[FS]\b",
            r"^GKS(?:T|K|DT|DK)\s+(1(?:15|30|45|60))\b",
            r"^GKSDBV\s+90(1(?:15|30|45|60))[FS]\b",
        )
        for pattern in patterns:
            m = re.search(pattern, typ)
            if m:
                suffix = m.group(1)
                values.setdefault("height_mm", 100.0)
                values.setdefault("width_mm", float(int(suffix[1:]) * 10))
                break
    return values

def classify_article(article: dict) -> dict:
    typ = str(article.get("article_type") or "").upper().strip()
    prefix = typ.split()[0] if typ else ""
    raw = str(article.get("original_description") or "").lower()
    enhanced = str(article.get("enhanced_description") or "").lower()
    # Classify function from the most specific original-description terms first.
    if re.search(r"\b(cover|lid)\b", raw):
        if "reduc" in raw: function = "reducer_cover"
        elif re.search(r"\b(tee|t.branch|t.piece)\b", raw): function = "tee_cover"
        elif re.search(r"\b(intersection|cross)\b", raw): function = "cross_cover"
        elif re.search(r"\b(bend|elbow)\b", raw): function = "bend_cover"
        else: function = "straight_cover"
    elif re.search(r"\b(cross.over|crossover)\b", raw): function = "crossover"
    elif re.search(r"\b(intersection|four.way|4.way|cross.piece)\b", raw): function = "cross"
    elif re.search(r"\b(unequal tee|tee|t.branch|t.piece|t.junction)\b", raw): function = "tee"
    elif re.search(r"\b(reducer|reduction|reducing)\b", raw): function = "reducer"
    elif re.search(r"\b(bend|elbow)\b", raw): function = "bend"
    elif re.search(r"\b(connector|coupler|splice|joint plate|connecting piece|connection sleeve)\b", raw): function = "connector"
    elif re.search(r"\b(threaded rod|washer|nut|bolt|anchor|screw|fastener)\b", raw): function = "fastener"
    elif re.search(r"\b(bracket|support|profile rail|hanger|clamp|clamping|suspension|wall fastening)\b", raw): function = "support"
    elif re.search(r"\b(cable ladder|cable tray|wire mesh tray|mesh cable tray)\b", raw): function = "straight"
    else: function = "unknown"

    # LG is OBO's straight ladder range. Some master descriptions are sparse;
    # classify the article type, not just the presence of "ladder" in prose.
    # LMFV/LVG/LKS remain accessories, never straight ladder articles.
    if prefix == "LG" and re.match(r"^LG\s+\d{3,4}\s+VS\s+(?:FT|FS)\b", typ):
        function = "straight"
    # A clamp, connector or barrier is never a straight ladder/tray, even
    # when the description contains "cable ladder" or "cable tray".
    if prefix in {"LKS"} or re.search(r"\b(clamping piece|barrier strip|divider)\b", raw):
        function = "support" if prefix == "LKS" or "clamping" in raw else "divider"
    # Known type-prefix mappings cover ambiguous original descriptions.
    if prefix in {"GR", "SGR", "GSV", "GEV", "GUV", "GAV"} or "wire mesh" in raw or "mesh cable tray" in raw:
        family = "wire_mesh_tray"
    elif (prefix in {"LK", "LT", "LVG", "LGVG", "LWVG", "LMFV", "LKS", "LGB", "LGR", "LG"}
          or "cable ladder" in raw and "cable tray and cable ladder" not in raw):
        family = "cable_ladder"
    elif (prefix in {"SKS", "EKS", "GKS", "SKSU", "RB", "RBV", "RT", "RK", "REV", "RWVL", "RLVK", "RLVL", "GKSLVL", "GKST", "GKSB", "GKSBV", "GKSK", "GKSDBV", "GKSDK", "GKSDT", "GDRL"}
          or "cable tray" in raw and "cable tray and cable ladder" not in raw):
        family = "perforated_tray"
    elif function in {"support", "fastener"}:
        family = "shared_support" if function == "support" else "shared_fixing"
    else:
        family = "unknown"

    # Original descriptions can mention accessories generically; prefix is not proof of function.
    tokens = typ.split()
    code = next((t for t in reversed(tokens) if t in FINISH_LABELS), None)
    if code is None:
        for token, value in [("hot-dip galvan", "FT"), ("strip-galvan", "FS"),
                             ("electrogalvan", "G"), ("double-dip", "DD")]:
            if token in raw or token in enhanced:
                code = value
                break
    return {"function": function, "family": family, "finish_code": code,
            "series": prefix, "subtype": classify_subtype(raw, typ, function)}

def requirement_function(req: dict) -> str:
    spec = req.get("specifications") or {}
    component = spec.get("component_type", "unclassified")
    description = (req.get("original_description") or "").lower()
    if component == "cover":
        subtype = spec.get("cover_subtype", "unknown")
        if subtype in {"straight", "bend", "vertical_bend", "tee", "cross", "reducer"}:
            return ("bend_cover" if subtype == "vertical_bend" else f"{subtype}_cover")
        return "unknown_cover"
    # Backward compatibility for older Stage 1 outputs without CoverSpec.
    if "cover" in description or "lid" in description:
        if "reduc" in description: return "reducer_cover"
        if "tee" in description or "t branch" in description: return "tee_cover"
        if "intersection" in description or "four-way" in description: return "cross_cover"
        if "bend" in description: return "bend_cover"
        return "straight_cover"
    if component == "unclassified" and "cross member" in description:
        return "unclassified"  # structural member vs junction remains unresolved
    if component == "unclassified" and "intersection" in description:
        return "cross"  # four-way junction, not crossover
    return component

def retrieval_policy(req: dict) -> dict:
    function = requirement_function(req)
    family = req.get("intended_system_family") or req.get("system_family", "unknown")
    direct = {function}
    assembly = set()
    if function in {"bend", "tee", "cross", "reducer"}:
        assembly = {"connector"}
    if function == "straight":
        assembly = {"connector"}  # straight connectors, not alternative main articles
    if function == "connector":
        direct = {"connector"}
    if function == "support": direct = {"support"}
    if function == "fastener": direct = {"fastener"}
    return {"function": function, "family": family, "direct": direct, "assembly": assembly}

def requirement_search_text(req: dict) -> str:
    spec = req.get("specifications") or {}
    policy = retrieval_policy(req)
    attrs = " ".join(f"{k}={v}" for k, v in spec.items() if v is not None and k != "component_type")
    return (f'{policy["family"]} {policy["function"]} {attrs} '
            f'{(req.get("finish") or {}).get("surface_finish", "unknown")} '
            f'{req.get("original_description", "")[:450]}')

def load_assembly_library(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("Assembly library must be a list")
    required = {"template_id", "system_family", "component_type", "approval_status", "parts"}
    for template in data:
        if not isinstance(template, dict) or not required.issubset(template):
            raise ValueError("Invalid assembly template: missing required fields")
        if template["approval_status"] not in {"provisional", "engineer_approved"}:
            raise ValueError("Unknown assembly approval status")
    return data

def retrieve_candidates(requirements: list[dict], article_index: dict,
                        top_k: int = 12, assembly_library: list[dict] | None = None) -> dict:
    queries = [requirement_search_text(r) for r in requirements]
    vectors = []
    for start in range(0, len(queries), EMBEDDING_BATCH_SIZE):
        response = get_client().embeddings.create(model=article_index["embedding_model"],
                                             input=queries[start:start + EMBEDDING_BATCH_SIZE])
        vectors.extend(x.embedding for x in sorted(response.data, key=lambda x: x.index))
    q = np.asarray(vectors, dtype=np.float32)
    q /= np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-12)
    scores = q @ article_index["vectors"].T
    articles = article_index["articles"]
    metadata = [classify_article(a) for a in articles]
    by_number = {str(a["article_number"]): i for i, a in enumerate(articles)}
    results = {}
    for row, req in enumerate(requirements):
        policy = retrieval_policy(req)
        family, function = policy["family"], policy["function"]
        finish = (req.get("finish") or {}).get("surface_finish", "unknown")
        finish_code = FINISH_CODES.get(finish)
        is_main = function == "straight" and family in MAIN_FAMILIES
        spec = req.get("specifications") or {}
        widths = [spec.get(k) for k in ("width_mm", "main_width_mm", "inlet_width_mm") if spec.get(k) is not None]
        # GKS dimensions may also be supplied in Stage 1 raw text for an
        # unclassified component. Do not infer from article codes alone.
        if not widths:
            w = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*W\b", req.get("original_description", ""), re.I)
            if w: widths = [float(w.group(1))]
        subtype = requirement_subtype(req)
        direct, assembly, fallback = [], [], []
        for i, a in enumerate(articles):
            m = metadata[i]
            role = ("direct" if m["function"] in policy["direct"] else
                    "assembly_component" if m["function"] in policy["assembly"] else None)
            if role is None:
                continue
            # Shared supports/fixings are system-neutral; unknown family is review-only.
            allowed = (m["family"] == family or
                       m["family"] in {"shared_support", "shared_fixing"} and function in {"support", "fastener"} or
                       family in {"shared_support", "shared_fixing"} and m["family"] in {family, "unknown"})
            if not allowed and m["family"] != "unknown":
                continue
            if is_main and finish_code and m["finish_code"] != finish_code:
                continue  # main products: known requested finish must match
            score = float(scores[row, i])
            if finish_code and m["finish_code"] == finish_code:
                score += 0.07 if is_main else 0.018
            elif finish_code and not is_main and m["finish_code"] is not None:
                score -= 0.005  # accessory finish alternatives remain competitive
            if widths and any(re.search(rf"(?<!\d){int(w)}\s*mm(?!\d)", article_search_text(a), re.I)
                              for w in widths):
                score += 0.035
            # Rerank dimensions only when reliably extracted; missing attributes stay unknown.
            dims = dimensions_for_ranking(a, function)
            for key, requested in (("width_mm", widths[0] if widths else None),
                                   ("height_mm", spec.get("height_mm"))):
                if requested is not None and dims.get(key) is not None:
                    gap = abs(float(requested) - dims[key])
                    score += 0.32 / (1 + gap / 30)
                    if gap > max(100, float(requested) * 0.5):
                        score -= 0.22
            if spec.get("thickness_mm") is not None and dims.get("thickness_mm") is not None:
                delta = dims["thickness_mm"] - float(spec["thickness_mm"])
                score += 0.045 / (1 + abs(delta) / 0.2)
                if delta < 0: score -= min(0.04, abs(delta) * 0.02)
            if subtype != "unknown" and function in {"support", "fastener", "connector"}:
                score += 0.18 if m["subtype"] == subtype else -0.13
            # Prefer exact connector subtype and functional terms.
            connector_subtype = spec.get("connector_subtype")
            if function == "connector" and connector_subtype:
                original = str(a.get("original_description") or "").lower()
                synonyms = {"adjustable": ("adjustable", "articulated"),
                            "straight": ("straight",), "angle": ("angle", "corner")}
                if any(x in original for x in synonyms.get(connector_subtype, (connector_subtype,))):
                    score += 0.10
                else:
                    score -= 0.10
            # Commercial series preference: modest boost after engineering dimensions.
            # Do not make it a hard filter or erase dimensional deviations.
            if family == "perforated_tray" and function == "straight" and role == "direct":
                prefs = OFFER_PREFERENCES.get(family, {})
                series_order = prefs.get("preferred_series", [])
                if m["series"] in series_order:
                    rank = series_order.index(m["series"])
                    score += float(prefs.get("preference_bonus", 0)) / (rank + 1)
            # A candidate with known mismatched dimensions is still visible
            # as an alternative, but cannot dominate an exact variant.
            item = {**a, "retrieval_score": round(score, 4), "candidate_role": role,
                    "classified_function": m["function"], "classified_family": m["family"],
                    "classified_finish": m["finish_code"], "classified_subtype": m["subtype"]}
            (fallback if m["family"] == "unknown" else direct if role == "direct" else assembly).append(item)

        def pick(pool, limit):
            chosen, series_counts = [], defaultdict(int)
            for a in sorted(pool, key=lambda x: x["retrieval_score"], reverse=True):
                series = a["article_type"].split()[0].upper()
                if series_counts[series] >= 6:
                    continue
                chosen.append(a)
                series_counts[series] += 1
                if len(chosen) >= limit: break
            return chosen

        # Reserve a preferred-series candidate in the direct shortlist, so
        # the LLM can compare it with the closest technical alternative.
        if family == "perforated_tray" and function == "straight":
            preferred = OFFER_PREFERENCES.get(family, {}).get("preferred_series", [])
            if preferred:
                direct.sort(key=lambda a: a["retrieval_score"], reverse=True)

        # Explicit customer number is an exact lookup, never silently dropped.
        customer_no = req.get("customer_article_number")
        pinned = []
        if customer_no is not None and str(customer_no) in by_number:
            i = by_number[str(customer_no)]
            pinned = [{**articles[i], "candidate_role": "customer_specified",
                       "classified_function": metadata[i]["function"],
                       "classified_family": metadata[i]["family"],
                       "classified_finish": metadata[i]["finish_code"], "classified_subtype": metadata[i]["subtype"],
                       "retrieval_score": None}]
        n_assembly = min(5, max(0, top_k // 3 + 1)) if policy["assembly"] else 0
        if function in {"support", "fastener"} and subtype != "unknown":
            matching_subtype = [a for a in direct if a["classified_subtype"] == subtype]
            if matching_subtype:
                direct = matching_subtype
        primary = pick(direct, top_k - n_assembly)
        extra = pick(assembly, n_assembly)
        # Reserve a few slots for matching-dimension same-family variants;
        # don't allow the embedding ranking to hide a dedicated fitting.
        if widths and function in {"bend", "tee", "cross", "bend_cover", "tee_cover", "cross_cover"}:
            target_w = float(widths[0])
            exact = [a for a in direct if a.get("ranking_dimensions", {}).get("width_mm") == target_w]
            for candidate in sorted(exact, key=lambda x: x["retrieval_score"], reverse=True)[:3]:
                if not any(x["article_number"] == candidate["article_number"] for x in primary):
                    primary = [candidate] + primary[:max(0, top_k - n_assembly - 1)]
        if function == "straight" and family in MAIN_FAMILIES:
            # Dedicated straight-joint connectors are retrieved separately, not as tray substitutes.
            eligible = []
            for i, a in enumerate(articles):
                m = metadata[i]
                if m["family"] != family or m["function"] != "connector": continue
                desc = str(a.get("original_description") or "").lower()
                if not re.search(r"straight|joint connector|splice|longitudinal connector", desc): continue
                eligible.append({**a, "retrieval_score": round(float(scores[row, i]) + (0.08 if m["finish_code"] == finish_code else 0), 4),
                                 "candidate_role": "straight_connector", "classified_family": family,
                                 "classified_function": "connector", "classified_finish": m["finish_code"]})
            straight_pool = pick(eligible, 5)
        else:
            straight_pool = []
        # Ensure a commercially preferred GKS alternative is visible even when
        # dimension-aware ranking puts it just outside top_k.
        if family == "perforated_tray" and function == "straight":
            preferred_gks = next((a for a in sorted(direct, key=lambda x: x["retrieval_score"], reverse=True)
                                  if a["article_type"].upper().startswith("GKS ")), None)
            if preferred_gks and all(a["article_number"] != preferred_gks["article_number"] for a in primary):
                primary = primary[:max(0, top_k - 1)] + [preferred_gks]
        if not primary and not extra:
            extra = pick(fallback, min(2, top_k))
        # Reserve pinned identity separately even when it is not functionally suitable.
        templates = [t for t in (assembly_library or [])
                     if t.get("system_family") == family and t.get("component_type") == function
                     and t.get("approval_status") in {"engineer_approved", "provisional"}
                     and (not t.get("width_mm") or t.get("width_mm") in widths)]
        results[req["requirement_id"]] = {
            "customer_article": pinned, "direct_candidates": primary,
            "assembly_candidates": extra, "straight_connector_candidates": straight_pool,
            "unknown_family_fallback": pick(fallback, 2),
            "approved_assembly_templates": templates,
            "retrieval_warning": "No eligible direct articles" if not primary else None,
        }
    return results

def selection_stage(req: dict) -> int:
    f = requirement_function(req)
    if f == "straight": return 1
    if f in {"bend", "tee", "cross", "reducer", "crossover"}: return 2
    if f == "connector" or "cover" in f or f in {"divider"}: return 3
    return 4

def match_requirements(requirements: list[dict], shortlists: dict) -> Stage2Selections:
    fields = ("article_number", "article_type", "original_description", "enhanced_description",
              "uom", "candidate_role", "classified_family", "classified_function", "classified_finish", "classified_subtype")
    compact = {}
    for rid, pools in shortlists.items():
        compact[rid] = {k: ([{f: a.get(f) for f in fields} for a in v] if k.endswith("candidates")
                             or k in {"customer_article", "unknown_family_fallback"} else v)
                        for k, v in pools.items()}
    ordered = sorted(requirements, key=selection_stage)
    payload = {"requirements_in_engineering_order": ordered, "candidate_pools": compact, "offer_preferences": OFFER_PREFERENCES}
    response = get_client().responses.parse(model=MODEL, instructions=SYSTEM_PROMPT,
                                      input=json.dumps(payload, ensure_ascii=False),
                                      text_format=Stage2Selections)
    if response.output_parsed is None:
        raise RuntimeError("No parsed matching response")
    matches = response.output_parsed
    expected = {r["requirement_id"] for r in requirements}
    actual = [m.requirement_id for m in matches.matches]
    if set(actual) != expected or len(actual) != len(expected):
        raise ValueError("Stage 2 must return exactly one selection per requirement")
    for m in matches.matches:
        req = next(r for r in requirements if r["requirement_id"] == m.requirement_id)
        # Engineering order is determined by Python, not the LLM.
        m.selection_stage = selection_stage(req)
        if m.solution_type == "unresolved" and m.parts:
            m.review_candidates.extend(p.article_number for p in m.parts)
            m.parts = []
    return matches

def select_commercial_gks(req: dict, pools: dict) -> tuple[str | None, str | None]:
    """Deterministic GKS commercial option, never an engineering approval."""
    if (req.get("system_family") != "perforated_tray"
            or requirement_function(req) != "straight"):
        return None, None
    spec = req.get("specifications") or {}
    requested = {k: spec.get(k) for k in ("width_mm", "height_mm", "thickness_mm")}
    requested_finish = (req.get("finish") or {}).get("surface_finish", "unknown")
    expected_finish = FINISH_CODES.get(requested_finish)
    options = []
    for article in pools.get("direct_candidates", []):
        if not str(article.get("article_type", "")).upper().startswith("GKS "):
            continue
        if article.get("classified_family") != "perforated_tray" or article.get("classified_function") != "straight":
            continue
        if expected_finish and article.get("classified_finish") != expected_finish:
            continue
        dims = dimensions_for_ranking(article, "straight")
        if not dims.get("width_mm") or not dims.get("height_mm"):
            continue
        width = requested["width_mm"]
        height = requested["height_mm"]
        if width is None or height is None:
            continue
        # Commercial preference favors the nearest width, then height; thickness
        # remains a documented deviation, not a reason to hide the option.
        rank = (abs(dims["width_mm"] - width) / max(width, 1),
                abs(dims["height_mm"] - height) / max(height, 1),
                abs(dims.get("thickness_mm", 0) - (requested["thickness_mm"] or 0)))
        options.append((rank, article, dims))
    if not options:
        return None, "No same-finish, dimensionally documented GKS direct candidate in shortlist."
    _, article, dims = min(options, key=lambda item: item[0])
    differences = []
    for key, label in (("width_mm", "width"), ("height_mm", "height"), ("thickness_mm", "thickness")):
        if requested[key] is not None:
            supplied = dims.get(key)
            differences.append(f"{label}: requested {requested[key]:g} mm; GKS {supplied:g} mm" if supplied is not None else f"{label}: not documented for GKS")
    reason = ("Commercial GKS-first candidate for engineer review only. "
              + "; ".join(differences)
              + ". Do not assume structural/load suitability or customer acceptance; verify specifications before offering.")
    return str(article["article_number"]), reason

def verify_articles(matches: Stage2Selections, article_index: dict,
                    shortlists: dict | None = None, requirements: list[dict] | None = None) -> list[dict]:
    by_number = {str(a["article_number"]): a for a in article_index["articles"]}
    results = []
    for match in matches.matches:
        entry = match.model_dump()
        if entry["solution_type"] == "unresolved":
            entry["review_candidates"].extend(p["article_number"] for p in entry["parts"])
            entry["parts"] = []
            entry["straight_connectors"] = []
        for part in entry["parts"] + entry["straight_connectors"]:
            master = by_number.get(str(part["article_number"]))
            part["identity_verified"] = master is not None
            part["article_type"] = master.get("article_type") if master else None
            part["uom"] = master.get("uom") if master else None
            if not master:
                entry["review_questions"].append(f'Article {part["article_number"]} absent from master')
        # A commercial preference is a separate, unapproved proposal, not an offer part.
        commercial = entry.get("commercial_preferred_article_number")
        technical = entry.get("technical_alternative_article_number")
        for key, number in (("commercial_preferred_article_number", commercial),
                            ("technical_alternative_article_number", technical)):
            if number and str(number) not in by_number:
                entry["review_questions"].append(f"{key}: article {number} absent from master")
                entry[key] = None
        if commercial and entry.get("commercial_preferred_article_number"):
            candidate = by_number[str(commercial)]
            candidate_type = str(candidate.get("article_type") or "").upper()
            pool = (shortlists or {}).get(entry["requirement_id"], {}).get("direct_candidates", [])
            in_pool = any(str(a.get("article_number")) == str(commercial) for a in pool)
            if not candidate_type.startswith("GKS ") or not in_pool:
                entry["review_questions"].append("Commercial proposal is not a supplied GKS direct candidate")
                entry["commercial_preferred_article_number"] = None
            elif not entry.get("commercial_preference_reason"):
                entry["review_questions"].append("Commercial GKS proposal requires documented deviations and approval")
        # Commercial recommendation is deterministic; the LLM cannot omit or reverse it.
        if requirements is not None:
            req = next((r for r in requirements if r["requirement_id"] == entry["requirement_id"]), None)
            if req is not None:
                number, rationale = select_commercial_gks(req, (shortlists or {}).get(entry["requirement_id"], {}))
                entry["commercial_preferred_article_number"] = number
                entry["commercial_preference_reason"] = rationale
                # The technical selection stays in parts; no commercial candidate is auto-offered.
        # Review candidates must not duplicate selected parts.
        selected_numbers = {str(p["article_number"]) for p in entry["parts"]}
        entry["review_candidates"] = list(dict.fromkeys(
            c for c in entry["review_candidates"] if str(c).strip() not in selected_numbers
        ))
        if entry["solution_type"] == "direct_match" and entry["deviations"]:
            entry["solution_type"] = "alternative_proposal"
        results.append(entry)
    return results

def load_quantity_policies(path: Path) -> dict:
    if not path.exists(): return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict): raise ValueError("Quantity policies must be keyed by requirement ID")
    return data

def calculate_quantities(verified: list[dict], requirements: list[dict],
                         quantity_policies: dict | None = None) -> list[dict]:
    policies = quantity_policies or {}
    by_id = {r["requirement_id"]: r for r in requirements}
    output = []
    for match in verified:
        req = by_id[match["requirement_id"]]
        observations = req.get("quantities", [])
        entry = {**match, "original_description": req["original_description"],
                 "customer_quantities": observations}
        policy = policies.get(match["requirement_id"], {})
        auto_equivalent = False
        # Safe numeric inference only: one verified 1m supply article and equal
        # customer counts in metres and pieces. Customer intent remains provisional.
        if not policy and len(observations) == 2 and len(entry["parts"]) == 1:
            part = entry["parts"][0]
            a, b = observations
            if (part.get("identity_verified") and part.get("piece_length_mm") == 1000
                    and {a.get("unit"), b.get("unit")} == {"m", "pcs"}
                    and float(a["value"]) == float(b["value"]) > 0):
                policy = {"mode": "equivalent_observations", "source_indices": [0, 1]}
                auto_equivalent = True
        mode = policy.get("mode", "single_source" if len(observations) == 1 else "unresolved")
        chosen = policy.get("source_indices", [0] if len(observations) == 1 else [])
        if any(not isinstance(i, int) or i < 0 or i >= len(observations) for i in chosen):
            raise ValueError(f'Invalid quantity source index: {match["requirement_id"]}')
        if mode not in {"single_source", "sum_groups", "separate_groups", "equivalent_observations", "unresolved"}:
            raise ValueError(f"Unknown quantity policy: {mode}")
        if mode == "single_source" and len(chosen) != 1: mode = "unresolved"
        if mode == "sum_groups" and len(chosen) < 2: mode = "unresolved"
        if mode == "equivalent_observations" and len(chosen) < 2: mode = "unresolved"
        if mode == "separate_groups" and not chosen: mode = "unresolved"
        if mode == "sum_groups" and len({observations[i]["unit"] for i in chosen}) != 1:
            mode = "unresolved"
        if mode == "equivalent_observations" and len({observations[i]["unit"] for i in chosen}) != 1:
            part = entry["parts"][0] if len(entry["parts"]) == 1 else {}
            convertible = (part.get("identity_verified") and part.get("piece_length_mm")
                           and {observations[i]["unit"] for i in chosen} <= {"m", "mm", "pcs"})
            if not convertible:
                mode = "unresolved"
        if mode == "equivalent_observations":
            part = entry["parts"][0] if len(entry["parts"]) == 1 else {}
            length = part.get("piece_length_mm")
            def physical_mm(q):
                v = float(q["value"])
                return v * (1000 if q["unit"] == "m" else length if q["unit"] == "pcs" else 1)
            if len({observations[i]["unit"] for i in chosen}) == 1:
                equivalent = len({float(observations[i]["value"]) for i in chosen}) == 1
            else:
                equivalent = bool(length and part.get("identity_verified")) and all(
                    math.isclose(physical_mm(observations[i]), physical_mm(observations[chosen[0]]), rel_tol=1e-9)
                    for i in chosen)
            if not equivalent:
                mode = "unresolved"
        if mode == "sum_groups":
            q0 = dict(observations[chosen[0]])
            q0["value"] = sum(float(observations[i]["value"]) for i in chosen)
            calc_inputs = [(chosen, q0)]
        elif mode == "equivalent_observations":
            # Use the linear observation if present, so supply rounding is deterministic.
            preferred = next((i for i in chosen if observations[i]["unit"] in {"m", "mm"}), chosen[0])
            calc_inputs = [(chosen, observations[preferred])]
        elif mode in {"single_source", "separate_groups"}:
            calc_inputs = [([i], observations[i]) for i in chosen]
        else:
            calc_inputs = []
        parts = entry["parts"]
        verified_parts = bool(parts) and all(p.get("identity_verified") for p in parts)
        results = []
        for indices, q in calc_inputs:
            status = {"status": "review_required", "reason": "No supported supply conversion"}
            value, unit = float(q["value"]), q["unit"]
            if entry["solution_type"] != "unresolved" and verified_parts and value >= 0:
                if entry["solution_type"] == "assembly_proposal":
                    if unit == "pcs" and value.is_integer() and all(p.get("quantity_per_assembly") is not None and p["quantity_per_assembly"] > 0 for p in parts):
                        status = {"status": "assembly_quantities_provisional" if entry["assembly_approval"] != "engineer_approved" else "assembly_quantities_calculated",
                                  "parts": [{"article_number": p["article_number"], "pieces": value * p["quantity_per_assembly"]} for p in parts]}
                elif len(parts) == 1:
                    part = parts[0]
                    length = part.get("piece_length_mm")
                    if unit in {"m", "mm"} and length and length > 0 and part.get("supply_evidence"):
                        demand_mm = value * (1000 if unit == "m" else 1)
                        pieces = math.ceil(demand_mm / length - 1e-10)
                        status = {"status": "calculated_physical_length", "pieces": pieces,
                                  "offered_length_m": round(pieces * length / 1000, 6)}
                    elif unit == "pcs" and value.is_integer() and str(part.get("uom") or "").lower() in {"st", "pcs", "pc", "ea", "each"}:
                        status = {"status": "customer_quantity_preserved", "offered_pieces": int(value)}
            results.append({"source_indices": indices, "source_cells": [c for i in indices for c in observations[i].get("source_cells", [])],
                            "customer_value": value, "customer_unit": unit, **status})
        if mode == "unresolved":
            # Scenario-only physical calculations: preserve every independent
            # source column, but never silently make one the final offer.
            scenarios = []
            if entry["solution_type"] != "unresolved" and verified_parts and len(parts) == 1:
                part = parts[0]
                length = part.get("piece_length_mm")
                for i, q in enumerate(observations):
                    value, unit = float(q["value"]), q.get("unit")
                    scenario = {"source_index": i, "source_cells": q.get("source_cells", []),
                                "customer_value": value, "customer_unit": unit}
                    if unit in {"m", "mm"} and length and length > 0 and part.get("supply_evidence"):
                        pieces = math.ceil(value * (1000 if unit == "m" else 1) / length - 1e-10)
                        scenario.update({"pieces": pieces, "offered_length_m": round(pieces * length / 1000, 6)})
                    elif unit == "pcs" and value.is_integer() and str(part.get("uom") or "").lower() in {"st", "pcs", "pc", "ea", "each"}:
                        scenario["offered_pieces"] = int(value)
                    scenarios.append(scenario)
            results = [{"status": "review_required", "reason": "Quantity source relationship not established",
                        "observations": observations, "source_scenarios_not_offered": scenarios}]
        statuses = [r["status"] for r in results]
        if entry["solution_type"] == "unresolved": final_status = "not_applicable"
        elif not statuses or any(s == "review_required" for s in statuses): final_status = "review_required"
        elif auto_equivalent or entry["solution_type"] in {"alternative_proposal", "assembly_proposal"} or entry["deviations"] or any("provisional" in s for s in statuses):
            final_status = "provisional"
        else: final_status = "calculated"
        # Commercial quotation metres are distinct from rounded physical supply.
        # Only assign a quoted value for an explicitly resolved single length source.
        entry["quoted_quantity_m"] = None
        entry["physical_supply_pieces"] = None
        entry["physical_supply_length_m"] = None
        if mode in {"single_source", "equivalent_observations"} and len(calc_inputs) == 1:
            _, source_quantity = calc_inputs[0]
            if source_quantity.get("unit") in {"m", "mm"}:
                value = float(source_quantity["value"])
                entry["quoted_quantity_m"] = round(value if source_quantity["unit"] == "m" else value / 1000, 6)
        if len(results) == 1 and results[0].get("status") == "calculated_physical_length":
            entry["physical_supply_pieces"] = results[0]["pieces"]
            entry["physical_supply_length_m"] = results[0]["offered_length_m"]
        entry["quantity_policy"] = mode
        entry["quantity_reconciliation_note"] = (
            "Equivalent 1m supply observations inferred mathematically; confirm both sources refer to the same demand."
            if auto_equivalent else None)
        entry["quantity_results"] = results
        entry["quantity_status"] = final_status
        entry["straight_connector_quantity"] = ({"status": "review_required", "reason": "Joint count and overlap with customer connector lines unconfirmed"}
                                                if entry["straight_connectors"] else None)
        output.append(entry)
    if {x["requirement_id"] for x in output} != set(by_id) or len(output) != len(by_id):
        raise ValueError("Missing or duplicate Stage 2 results")
    # Restore customer order for traceable BOQ export.
    rank = {r["requirement_id"]: i for i, r in enumerate(requirements)}
    return sorted(output, key=lambda x: rank[x["requirement_id"]])

def display_matches(offer: list[dict]):
    import pandas as pd
    from IPython.display import display
    display(pd.DataFrame([{
        "Requirement": x["requirement_id"], "Stage": x["selection_stage"],
        "System": x["system_id"], "Outcome": x["solution_type"],
        "Articles": ", ".join(p.get("article_type") or p["article_number"] for p in x["parts"]),
        "Commercial GKS proposal": x.get("commercial_preferred_article_number"),
        "Commercial rationale": x.get("commercial_preference_reason"),
        "Technical alternative": x.get("technical_alternative_article_number"),
        "Quantity": x["quantity_status"], "Quantity policy": x["quantity_policy"],
        "Deviations": "; ".join(x["deviations"]),
    } for x in offer]))

def export_matches(offer: list[dict], output_dir: Path, systems: list[dict] | None = None,
                   shortlists: dict | None = None):
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "stage2_offer_review.json").write_text(json.dumps(offer, indent=2, ensure_ascii=False), encoding="utf-8")
    (output_dir / "selected_systems.json").write_text(json.dumps(systems or [], indent=2, ensure_ascii=False), encoding="utf-8")
    if shortlists is not None:
        (output_dir / "candidate_shortlists.json").write_text(json.dumps(shortlists, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {len(offer)} requirements to {output_dir.resolve()}")
