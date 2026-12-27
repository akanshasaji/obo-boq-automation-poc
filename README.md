# OBO BOQ Studio

**AI-assisted cable-support BOQ preparation | Streamlit proof of concept**

> **Status:** Internal engineering-review POC, not an autonomous quotation or pricing system. Engineers must validate substitutions, quantities, accessories and specification deviations before export.

## 1. Purpose

OBO India engineers currently interpret customer enquiries, identify compatible OBO catalogue articles, reconcile quantities, and prepare BOQs manually. Customer descriptions often differ from catalogue terminology and can omit critical dimensions, finish, installation or compatibility requirements.

OBO BOQ Studio accelerates this work by extracting requirements from an Excel enquiry, retrieving candidate articles from a controlled article index, proposing technical solutions, and presenting them for engineer approval. It exports approved technical BOQ lines into an OBO workbook. **It does not calculate prices or guarantee technical compliance.**

### Current scope

- Excel (`.xlsx`) customer enquiries. **PDF input is a future objective, not a currently implemented upload format.**
- Stage 1: structured requirement extraction, scope classification, source references and validation.
- Stage 2: article retrieval, matching, identity verification, technical deviations, alternatives and quantity reconciliation.
- Engineer review: choose a candidate, inspect its catalogue description and warnings, edit quantity, approve/reject, optionally add supported accessory components with explicit quantities.
- Project dashboard: create, reopen, and manually delete projects; best-effort deletion after five days.
- Excel export: project name on cover, blank customer address, approved technical lines with article type/number/description/quantity and units, retained T&C sheet. No price calculations.

## 2. User workflow

```text
Shared-password login
  -> Projects dashboard
      -> Create project -> upload .xlsx -> processing screen
          -> Stage 1 -> Stage 2 -> review suggestions
      -> Open existing project -> resume review (no new AI call)
  -> Select article / inspect alternatives and deviations
  -> Enter quantities and optional additional components
  -> Approve or reject -> download technical BOQ (.xlsx)
```

**Important:** Alternatives are mutually exclusive choices for the main article. Additional components are separate BOQ lines, not alternatives. Do not assume that the presence of an accessory candidate means its quantity or compatibility has been confirmed.

## 3. Architecture and code map

Streamlit is both the web UI and the server-side Python application. There is no separate REST API, queue service or database in the current POC. The engineering modules are intentionally kept independent of the UI.

```text
obo-boq-automation-poc/
├── frontend/
│   ├── app.py                 # Login, dashboard, upload, progress, review dialog, download
│   ├── review_data.py         # Stage 2 JSON -> review rows; article lookup and validation
│   ├── project_store.py       # Filesystem projects, approvals, cleanup and deletion
│   └── exporter.py            # Writes approved technical lines to OBO Excel template
├── engine/
│   ├── pipeline.py            # Orchestrates Stage 1 -> Stage 2
│   ├── stage1/                # Extraction models, functions and constants
│   ├── stage2/                # Retrieval/matching models, functions and constants
│   └── stage1.py              # Legacy/compatibility file: inspect references before removing
├── data/
│   ├── obo_article_index.npz  # Controlled article catalogue/index
│   ├── boq_template.xlsx     # OBO export workbook
│   ├── enquiries/            # Temporary uploaded files (ignored by Git)
│   └── output/               # Temporary generated JSON/reviews (ignored by Git)
├── tests/                    # Regression, project store, UI adapter and export tests
├── run_pipeline.py           # CLI entry point for engine testing
├── requirements.txt
└── .gitignore
```

The runtime storage root can be overridden using `OBO_STORAGE_ROOT`; consult `frontend/project_store.py` for the exact paths. On the current filesystem implementation, each project has a sanitized name plus a unique suffix, with `project.json`, generated Stage 1/Stage 2 outputs, and optionally `review_state.json`.

### Key data contracts

- Stage 1 produces structured customer requirements with source references and ambiguities.
- Stage 2 produces `stage2_offer_review.json`, `candidate_shortlists.json`, and `selected_systems.json`.
- `frontend/review_data.py` maps these outputs into editable review rows. **Resolve descriptions and article identity by exact article number from the catalogue index**; never reuse one candidate's description for another article.
- `review_state.json` holds saved engineer decisions and a revision counter. `project.json` holds project metadata/status. The original AI results remain separate from human decisions.
- The exporter uses **approved** rows and explicitly included components only. Pending/rejected lines must not silently appear in the final BOQ.

## 4. Local setup

**Prerequisites:** Python 3.12 recommended, Git, an OpenAI API key, and authorized access to the OBO article index/template.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export OPENAI_API_KEY='YOUR_KEY'
export APP_PASSWORD='YOUR_LONG_RANDOM_SHARED_PASSWORD'
export OBO_RETENTION_DAYS='5'
python -m streamlit run frontend/app.py
```

Do not paste real credentials into committed files. For local `.env` usage, ensure it is excluded by `.gitignore` and loaded explicitly if required by your setup.

### Tests

```bash
python -m pytest tests
```

Use saved test fixtures and mocked OpenAI responses for fast, repeatable regression checks. Run at least one real enquiry end-to-end before release; passing import tests alone does not verify article matching or engineering correctness. Compare representative outputs against the original notebook baselines, including LG ladder retrieval, GKS-first preference, quantity policy, and unresolved items.

### CLI engine test

```bash
python run_pipeline.py \
  --enquiry path/to/customer_enquiry.xlsx \
  --index data/obo_article_index.npz \
  --output output/local-test
```

This CLI example is for the existing runner; confirm its flags with `python run_pipeline.py --help` after future refactors.

## 5. Deployment: Streamlit Community Cloud

1. Push the application to a **private** GitHub repository, after confirming permission to host the proprietary catalogue/index and BOQ template.
2. Deploy from GitHub with branch `main` and entry point `frontend/app.py`. Keep `requirements.txt` at the repository root.
3. Select Python 3.12 if available, consistent with local testing.
4. Configure secrets in the Community Cloud app settings (never in Git):

```toml
OPENAI_API_KEY = "YOUR_KEY"
APP_PASSWORD = "YOUR_LONG_RANDOM_SHARED_PASSWORD"
OBO_RETENTION_DAYS = "5"
```

5. Test login, one real upload, progress updates, candidate descriptions, review persistence during the current instance lifetime, Excel export and manual deletion.
6. A push to `main` normally updates the deployed application; code changes can restart the container and lose local project history.

**Security:** Community Cloud secrets are server-side configuration, not user-facing values. Do not log secrets or send them to the browser. A shared password is only a lightweight POC gate and cannot identify individual engineers. A private GitHub repository does **not** automatically make the deployed app private; review Community Cloud sharing/access settings. Uploaded customer enquiry content is sent to the OpenAI API for processing. Obtain organizational approval before processing confidential customer data on third-party services.

## 6. Project storage and five-day retention

**Current implementation: temporary local filesystem.** Uploaded enquiries, JSON outputs and approval state may disappear on restart, sleep or redeployment. `OBO_RETENTION_DAYS=5` is a best-effort policy: cleanup runs during authenticated app usage, not at a guaranteed wall-clock time. It is not a backup or a compliance-grade retention/deletion guarantee.

Manual deletion removes the selected managed project's enquiry and output folders. Review state is saved after engineer decisions, with revision checks to avoid silent overwrites between browser sessions. Do not treat this as a transactional multi-user database.

### Recommended persistent-storage upgrade

For Community Cloud, use a **private external object-storage bucket**, e.g. Supabase Storage, plus a small metadata/locking strategy. Do **not** rely on `data/output` as durable storage. A storage migration is **not implemented in this POC**.

Suggested object keys:

```text
projects/{project_id}/project.json
projects/{project_id}/enquiry/customer_enquiry.xlsx
projects/{project_id}/stage1/...
projects/{project_id}/stage2/...
projects/{project_id}/review_state.json
```

Introduce a `ProjectStore` interface with local and cloud implementations. Preserve existing `create`, `get`, `update`, `list_projects`, `paths`/result-loading, `save_review`, `load_review_state`, `delete_project`, and `cleanup_expired` behavior, but replace direct path access with storage reads/downloads or short-lived job-local working directories. Store object references, not local absolute paths, in project metadata.

Use a **server-side service credential** in Streamlit secrets and a **private bucket**; never expose a privileged key to the browser. Use object version checks or a transactional metadata store for concurrent edits. Schedule cleanup externally (for example, a daily scheduled job) and verify that all objects under an expired project prefix are removed. Test migration and deletion on disposable projects before production use.

See the companion `PERSISTENT_STORAGE_PLAN.md` for a practical rollout checklist.

## 7. Export behavior and limitations

The exporter reuses the original workbook's BOQ/cover/T&C worksheets and attempts to preserve styles and fonts. It clears sample address and stale offer details, writes approved technical article lines and quantities, and does not compute prices. Confirm that quantities have appropriate units and that customer quoted quantities are not silently substituted with rounded supply pieces.

The source workbook contains legacy WMF drawings and Excel validation extensions; `openpyxl` may not preserve all such features. **Pixel-identical export fidelity is not guaranteed.** Visually inspect representative workbooks in Excel before issuing formal offers. Existing T&C wording is retained, not newly approved commercial terms.

## 8. Developer handover / safe change process

1. **Preserve engine behavior:** Avoid editing Stage 1/2 prompts, article retrieval or quantity logic while making frontend changes. Capture before/after regression outputs if changes are necessary.
2. **Update data contracts deliberately:** If Stage 2 JSON fields change, update `review_data.py`, tests and exporter together.
3. **Validate article identity:** The selected article number, article type, enhanced description and unit must refer to the same catalogue record.
4. **Protect engineer decisions:** Never overwrite approved selections by rerunning the AI without an explicit reset or migration strategy.
5. **Test multiple components:** Alternatives vs additional parts, missing quantities, unresolved requirements, and duplicate components.
6. **Test security and retention:** Secret handling, project path validation, concurrent edits, manual deletion and expiry.
7. **Test the workbook:** Project name, blank address, fonts/styles, T&C preservation, unit labels and approved-only export.
8. **Keep documentation current:** Record changes to data schemas, deployment configuration, storage location and model/index versions.

## 9. Known limitations and roadmap

| Area | Current behavior | Future improvement |
|---|---|---|
| Inputs | Excel `.xlsx` | PDF ingestion with source traceability |
| Authentication | Shared password | Individual sign-in and authorization |
| Storage | Ephemeral local folders | Private persistent object storage |
| Cleanup | On authenticated visits | Scheduled, auditable retention job |
| AI processing | In-process/background thread | Durable job queue for long tasks |
| Pricing | Not implemented | Authorized price-list integration |
| Export fidelity | Best effort with `openpyxl` | Formal template regression/visual QA |
| Audit | Basic review state | User-attributed history and catalogue/model versioning |

## 10. Ownership and operational cautions

This is a proof of concept for engineering assistance. Product suitability, coating standards, load capacity, installation accessories and customer acceptance require human verification. Do not use the output as an automatically approved commercial or engineering offer.

Before handover, document the repository owner, Cloud app administrator, OpenAI project owner, catalogue update procedure and authorized data-retention policy in a private internal handover record (not in public README or committed secrets).
