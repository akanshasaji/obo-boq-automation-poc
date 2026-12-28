"""Three-view Streamlit POC. Existing engineering modules are not modified."""
from __future__ import annotations
import hmac
import json
import time
import os
import queue
import re
import sys
import threading
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from frontend import project_store as store
from frontend.exporter import create_workbook
from frontend.review_data import apply_article, load_json, prepare_review, validate_review

st.set_page_config(page_title="OBO | BOQ Studio", page_icon="📐", layout="wide")
st.markdown("""<style>
.block-container {max-width:1180px;padding-top:2.2rem;padding-bottom:3rem}
h1,h2,h3 {letter-spacing:-.035em}
.stButton button {border-radius:9px;min-height:2.5rem}
[data-testid="stMetric"] {border:1px solid #e5e7eb;border-radius:12px;padding:12px 16px}
[data-testid="stDialog"] {border-radius:16px}
</style>""", unsafe_allow_html=True)


def init():
    st.session_state.setdefault("view", "dashboard")
    st.session_state.setdefault("project_id", None)
    st.session_state.setdefault("revision", 0)
    st.session_state.setdefault("project_name", "")
    st.session_state.setdefault("job", None)
    st.session_state.setdefault("review", None)
    st.session_state.setdefault("choices", {})
    st.session_state.setdefault("details", {})


def sign_in():
    if st.session_state.get("authenticated"):
        return True

    expected = os.getenv("APP_PASSWORD")
    if not expected:
        try:
            expected = st.secrets.get("APP_PASSWORD")
        except Exception:
            expected = None
    if not expected:
        st.error("APP_PASSWORD is not configured on this server.")
        st.stop()

    # Only the login view uses a narrow, centered layout.
    st.markdown("""<style>
    .block-container {max-width:1180px;padding-top:3.5rem}
    div[data-testid="stForm"] {border:1px solid #e5e5e5;border-radius:16px;
        background:#ffffff;padding:1.6rem 1.8rem 1.4rem;
        box-shadow:0 12px 34px rgba(25,25,25,.045)}
    </style>""", unsafe_allow_html=True)
    _, center, _ = st.columns([1, 1.45, 1])
    with center:
        logo = ROOT / "frontend" / "assets" / "obo_logo.png"
        if logo.exists():
            _, logo_col, _ = st.columns([1, 1.1, 1])
            with logo_col:
                st.image(str(logo), use_container_width=True)
        st.markdown("<h2 style='text-align:center;margin-bottom:0'>Welcome back</h2>", unsafe_allow_html=True)
        st.markdown("<p style='text-align:center;color:#777;margin-top:.25rem'>Sign in to OBO BOQ Studio</p>", unsafe_allow_html=True)
        with st.form("login"):
            password = st.text_input("Access password", type="password", placeholder="Enter your password")
            submitted = st.form_submit_button("Sign in", type="primary", use_container_width=True)
        if submitted:
            if hmac.compare_digest(password, expected):
                st.session_state.authenticated = True
                st.rerun()
            st.error("Incorrect password")
        st.markdown("<p style='text-align:center;color:#999;font-size:.8rem;margin-top:1.5rem'>Authorized OBO personnel only · Internal proof of concept</p>", unsafe_allow_html=True)
    return False


def load_review(folder: Path):
    offer = load_json(folder / "stage2" / "stage2_offer_review.json")
    shortlists = load_json(folder / "stage2" / "candidate_shortlists.json")
    review, choices = prepare_review(offer, shortlists, ROOT / "data" / "obo_article_index.npz")
    st.session_state.review = review
    st.session_state.choices = choices
    st.session_state.details = {r["requirement_id"]: r for r in offer}
    project_id = st.session_state.get("project_id")
    if project_id:
        saved = store.load_review_state(project_id)
        if saved:
            saved_rows = {r["Requirement ID"]: r for r in saved["rows"]}
            for i, r in review.iterrows():
                old = saved_rows.get(r["Requirement ID"])
                if old:
                    for key in review.columns:
                        if key in old:
                            review.at[i, key] = old[key]
            st.session_state.review = review
        st.session_state.revision = store.get(project_id).get("revision", 0)
    st.session_state.view = "review"


def safe_project_slug(name):
    return (re.sub(r"[^a-zA-Z0-9_-]+", "-", name).strip("-")[:45] or "project").lower()


def run_worker(enquiry_path, index_path, out_dir, events):
    try:
        from engine.pipeline import run_pipeline
        run_pipeline(enquiry_path, index_path, out_dir, progress=lambda msg: events.put(("progress", msg)))
        events.put(("complete", str(out_dir)))
    except Exception as exc:
        events.put(("error", f"{type(exc).__name__}: {exc}"))


def start_job(uploaded, project_name):
    metadata, enquiry_path, out_dir = store.create(project_name, uploaded.getvalue())
    job_id = metadata["id"]
    st.session_state.project_id = job_id
    st.session_state.revision = 0
    events = queue.Queue()
    thread = threading.Thread(target=run_worker, args=(enquiry_path, ROOT / "data" / "obo_article_index.npz", out_dir, events), daemon=True)
    st.session_state.job = {"id": job_id, "events": events, "thread": thread, "messages": [], "status": "running", "out_dir": out_dir}
    st.session_state.project_name = project_name
    st.session_state.view = "processing"
    thread.start()


def header():
    left, right = st.columns([5, 1])
    left.markdown("### OBO / BOQ Studio")
    if right.button("Log out", key="logout"):
        st.session_state.clear()
        st.rerun()
    if st.session_state.view != "dashboard" and st.button("← All projects", key="all_projects"):
        st.session_state.view = "dashboard"
        st.rerun()
    st.divider()


@st.dialog("Delete project")
def delete_project_dialog(project_id, project_name):
    st.warning(f"Delete **{project_name}** permanently? The enquiry, generated suggestions and saved approvals will be removed.")
    st.caption("This action cannot be undone.")
    left, right = st.columns(2)
    if left.button("Cancel", use_container_width=True):
        st.rerun()
    if right.button("Delete permanently", type="primary", use_container_width=True):
        try:
            store.delete_project(project_id)
        except (ValueError, OSError, RuntimeError) as exc:
            st.error(f"Deletion failed: {exc}")
            return
        if st.session_state.get("project_id") == project_id:
            st.session_state.project_id = None
            st.session_state.review = None
        st.rerun()


def dashboard_view():
    st.title("Projects")
    st.caption(f"Recent BOQs · Projects are automatically deleted {store.RETENTION_DAYS} days after creation")
    if st.button("+ New project", type="primary"):
        st.session_state.project_id = None
        st.session_state.review = None
        st.session_state.project_name = ""
        st.session_state.view = "project"
        st.rerun()
    projects = store.list_projects()
    if not projects:
        st.info("No saved projects yet. Create one to get started.")
    for project in projects:
        with st.container(border=True):
            name_col, status_col, action_col, delete_col = st.columns([4, 2, 1, 1])
            name_col.markdown(f"**{project['name']}**")
            name_col.caption(project.get('created_at', '')[:16].replace('T', ' ') + ' UTC')
            status_col.write(project.get('status', 'unknown').capitalize())
            status_col.caption(f"{project.get('approved', 0)} approved")
            if action_col.button("Open", key=f"open_{project['id']}", disabled=project.get('status') != 'complete'):
                st.session_state.project_id = project['id']
                st.session_state.project_name = project['name']
                try:
                    load_review(store.restore_outputs(project['id']))
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not open project: {exc}")
            if delete_col.button("Delete", key=f"delete_{project['id']}", disabled=project.get("status") == "processing"):
                delete_project_dialog(project["id"], project["name"])


def project_view():
    st.title("Create a new BOQ")
    st.write("Upload a customer enquiry and generate technical article recommendations.")
    with st.container(border=True):
        with st.form("new_project"):
            name = st.text_input("Project name", value=st.session_state.project_name, placeholder="e.g. NBCC Navi Mumbai")
            uploaded = st.file_uploader("Customer enquiry (.xlsx)", type=["xlsx"])
            submitted = st.form_submit_button("Generate suggestions", type="primary", use_container_width=True)
        if submitted:
            if not name.strip() or uploaded is None:
                st.error("Enter a project name and upload an Excel enquiry.")
            elif not (ROOT / "data" / "obo_article_index.npz").exists():
                st.error("Missing data/obo_article_index.npz")
            elif st.session_state.job and st.session_state.job.get("status") == "running":
                st.warning("A job is already running in this session.")
            else:
                start_job(uploaded, name.strip())
                st.rerun()


@st.fragment(run_every="1s")
def processing_view():
    job = st.session_state.job
    st.title("Preparing your BOQ")
    st.caption("Please keep this browser tab open until processing completes.")
    if not job:
        st.error("No active job.")
        return
    while True:
        try:
            kind, message = job["events"].get_nowait()
        except queue.Empty:
            break
        if kind == "progress":
            job["messages"].append(message)
        elif kind == "complete":
            job["status"] = "complete"
            try:
                store.publish_outputs(job["id"])
            except Exception as exc:
                job["status"] = "error"
                job["error"] = "Could not save project to Supabase: " + str(exc)
                store.update(job["id"], status="failed", error=job["error"][:500])
        elif kind == "error":
            job["status"] = "error"
            job["error"] = message
            store.update(job["id"], status="failed", error=message[:500])
    stages = ["Reading enquiry", "Extracting requirements", "Validating", "Loading article index", "Retrieving candidate", "Matching requirements", "Verifying", "Reconciling", "Saving", "Complete"]
    done = min(len(job["messages"]), len(stages))
    st.progress(done / len(stages), text=job["messages"][-1] if job["messages"] else "Starting processing...")
    with st.container(border=True):
        for line in job["messages"][-7:]:
            st.write("✓ " + line)
    if job["status"] == "complete":
        try:
            load_review(job["out_dir"])
            st.rerun()
        except Exception as exc:
            st.error(f"Processing completed, but review loading failed: {exc}")
    elif job["status"] == "error":
        st.error(job.get("error", "Processing failed"))
        if st.button("Back to project setup"):
            st.session_state.view = "project"
            st.rerun()
    elif not job["thread"].is_alive() and job["events"].empty():
        st.error("The processing thread stopped without returning a result.")


@st.dialog("Review article", width="large")
def review_dialog(rid):
    df = st.session_state.review
    row = df[df["Requirement ID"] == rid].iloc[0]
    details = st.session_state.details.get(rid, {})
    choices = st.session_state.choices.get(rid, {})
    st.caption(rid + " · Customer requirement")
    st.write(row["Customer Specification"])
    if row["Warnings"]:
        st.warning(row["Warnings"])
    if details.get("solution_type") == "unresolved":
        st.info("This requirement was unresolved by Stage 2. Any candidate must be technically checked before approval.")
    existing = str(row["Article No"])
    options = [""] + list(choices)
    default = options.index(existing) if existing in options else 0
    selected = st.selectbox(
        "OBO article", options, index=default,
        key=f"selected_article_{rid}",
        format_func=lambda n: "Select an article" if not n else f"{choices[n].get('article_type', '')} · {n}",
    )
    if selected:
        candidate = choices[selected]
        st.caption(candidate.get("enhanced_description") or candidate.get("original_description") or "No verified catalogue description available")
        if candidate.get("uom"):
            st.caption(f"Article catalogue unit: {candidate['uom']}")
    with st.form(f"edit_{rid}"):
        current_qty = pd.to_numeric(row["Total Quantity"], errors="coerce")
        qty = st.number_input("Total quantity", min_value=0.0, value=float(current_qty) if pd.notna(current_qty) else 0.0, step=1.0)
        unit = str(row.get("Unit (review only)") or "").strip()
        st.caption(f"Customer quantity unit: {unit or 'unspecified'}")
        with st.expander("Technical reasoning and other considerations"):
            st.write(details.get("selection_reason") or "No reasoning provided.")
            for field, label in [("deviations", "Deviations"), ("review_questions", "Review questions")]:
                if details.get(field):
                    st.markdown(f"**{label}**")
                    for item in details[field]:
                        st.write("• " + item)
            if row["Commercial preference"]:
                st.write("Commercial preference:", row["Commercial preference"])
            if row["Technical alternative"]:
                st.write("Technical alternative:", row["Technical alternative"])
        # Additional assembly parts are distinct from alternative primary articles.
        # Never guess quantities; each included part requires engineer input.
        additional = []
        existing_extras = {}
        try:
            existing_extras = {str(x['article_number']): x for x in json.loads(row.get('Additional Components', '[]') or '[]')}
        except (ValueError, TypeError, KeyError):
            pass
        primary_number = selected or existing
        suggested_parts = list(details.get('parts') or []) + list(details.get('straight_connectors') or [])
        seen = set()
        with st.expander("Additional components (optional)", expanded=bool(existing_extras)):
            st.caption("These are components of the same solution, not substitutes for the primary article. Include only after confirming quantity and compatibility.")
            for part in suggested_parts:
                number = str(part.get('article_number') or '').strip()
                if not number or number == primary_number or number in seen or number not in choices:
                    continue
                seen.add(number)
                candidate = choices[number]
                old = existing_extras.get(number, {})
                st.markdown(f"**{candidate.get('article_type') or part.get('article_type') or number}** · {number}")
                included = st.checkbox("Include this component", value=bool(old.get('included', False)), key=f"inc_{rid}_{number}")
                component_unit = str(old.get('unit') or candidate.get('uom') or part.get('uom') or '').strip()
                st.caption(f"Unit: {component_unit or 'not specified — confirm before approval'}")
                quantity = st.number_input("Component quantity", min_value=0.0, value=float(old.get('quantity') or 0), step=1.0, key=f"component_qty_{rid}_{number}")
                additional.append(dict(article_number=number, article_type=candidate.get('article_type') or part.get('article_type') or '', description=candidate.get('enhanced_description') or candidate.get('original_description') or part.get('supply_evidence') or '', quantity=quantity, unit=component_unit, included=included))
        if not suggested_parts:
            st.caption("No assembly components were proposed by Stage 2.")
        decision = st.radio("Decision", ["Needs review", "Approved", "Rejected"], index=["Needs review", "Approved", "Rejected"].index(row["Status"]), horizontal=True)
        saved = st.form_submit_button("Save decision", type="primary", use_container_width=True)
    if saved:
        if decision == "Approved" and (not selected or qty <= 0):
            st.error("Choose a validated article and a positive quantity before approving.")
            return
        updated = df.copy()
        if selected and selected != existing:
            updated = apply_article(updated, st.session_state.choices, rid, selected)
        mask = updated["Requirement ID"] == rid
        updated.loc[mask, "Total Quantity"] = qty
        updated.loc[mask, "Status"] = decision
        if decision == "Approved" and any(x['included'] and x['quantity'] <= 0 for x in additional):
            st.error("Enter a positive quantity for each included additional component.")
            return
        updated.loc[mask, "Additional Components"] = json.dumps(additional)
        project_id = st.session_state.get("project_id")
        if project_id:
            try:
                new_revision = store.save_review(project_id, updated, st.session_state.revision)
            except RuntimeError as exc:
                st.error(str(exc))
                return
            st.session_state.revision = new_revision
        st.session_state.review = updated
        st.rerun()


def review_view():
    df = st.session_state.review
    if df is None:
        st.session_state.view = "project"
        st.rerun()
    st.caption(st.session_state.project_name)
    st.title("Review suggestions")
    st.write("Review one requirement at a time. Select a row's **Review** button to inspect alternatives and approve it.")
    a, b, c = st.columns(3)
    a.metric("Requirements", len(df))
    b.metric("Approved", int((df["Status"] == "Approved").sum()))
    c.metric("Remaining", int((df["Status"] == "Needs review").sum()))
    search, status_filter = st.columns([3, 1])
    query = search.text_input("Search requirements", placeholder="Specification, article, ID...")
    selected_status = status_filter.selectbox("Status", ["All", "Needs review", "Approved", "Rejected"])
    visible = df
    if selected_status != "All":
        visible = visible[visible["Status"] == selected_status]
    if query.strip():
        fields = ["Requirement ID", "Customer Specification", "Article type", "Article No"]
        visible = visible[visible[fields].fillna("").astype(str).apply(lambda x: x.str.contains(query, case=False, regex=False)).any(axis=1)]
    st.caption(f"Showing {len(visible)} of {len(df)} requirements")
    for _, row in visible.iterrows():
        rid = row["Requirement ID"]
        with st.container(border=True):
            cols = st.columns([3.4, 2, 1.2, 1.1])
            cols[0].markdown(f"**{rid}**")
            description = str(row["Customer Specification"]).replace("\n", " ")
            cols[0].caption(description[:190] + ("…" if len(description) > 190 else ""))
            cols[1].markdown(f"**{row['Article type'] or 'No selection'}**")
            cols[1].caption(str(row["Article No"] or "Unresolved"))
            quantity_label = str(row['Total Quantity']) if pd.notna(row['Total Quantity']) else '—'
            unit_label = str(row.get('Unit (review only)') or '').strip()
            cols[2].markdown(f"**{quantity_label} {unit_label}**")
            cols[2].caption(str(row['Status']))
            if cols[3].button("Review", key=f"review_{rid}", use_container_width=True):
                review_dialog(rid)
    st.divider()
    st.subheader("Export approved BOQ")
    approved = df[df["Status"] == "Approved"]
    errors = validate_review(df, st.session_state.choices)
    st.caption(f"{len(approved)} approved requirements will be included, with any explicitly approved additional components. Pending and rejected requirements are excluded.")
    if errors:
        st.error("; ".join(errors))
    if len(approved) and not errors:
        template = ROOT / "data" / "boq_template.xlsx"
        try:
            payload, notes = create_workbook(df, st.session_state.project_name, template)
            st.download_button("Download approved BOQ (.xlsx)", payload, file_name=f"OBO_BOQ_{safe_project_slug(st.session_state.project_name)}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")
            if notes:
                st.caption("Excel compatibility warning: some template features may not survive openpyxl export.")
        except Exception as exc:
            st.error(f"Export failed: {exc}")
    else:
        st.info("Approve at least one valid article to enable download.")
    if st.button("Create another project"):
        st.session_state.review = None
        st.session_state.view = "dashboard"
        st.rerun()


init()
if sign_in():
    # Runs on authenticated page requests; also schedule the cleanup command on Render
    # if strict deletion timing is required.
    try:
        store.cleanup_expired()
    except Exception as exc:
        st.error(f"Project storage unavailable: {exc}")
        st.stop()
    header()
    if st.session_state.view == "dashboard":
        dashboard_view()
    elif st.session_state.view == "project":
        project_view()
    elif st.session_state.view == "processing":
        processing_view()
    else:
        review_view()
