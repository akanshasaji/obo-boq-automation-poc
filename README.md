# OBO BOQ Studio

**AI-assisted cable-support BOQ preparation | Streamlit Community Cloud proof of concept**

> **Status:** Internal engineering-review POC. This is not an autonomous engineering approval, pricing, or quotation system. Engineers must verify article suitability, substitutions, quantities, accessories, and specification deviations before export.

## 1. Purpose and scope

OBO India engineers interpret customer enquiries, identify suitable OBO articles, reconcile quantities, and prepare bills of quantities (BOQs). Customer specifications may not directly match catalogue products and may omit dimensions, finishes, load requirements, or accessory details.

OBO BOQ Studio assists with this workflow:

- **Input:** Excel (`.xlsx`) customer enquiries. PDF ingestion is not implemented.
- **Stage 1:** Extract structured requirements, scope decisions, source references, ambiguities, and validation results.
- **Stage 2:** Retrieve candidate articles, propose matches and alternatives, verify identities, document deviations, and reconcile quantities.
- **Engineer review:** Inspect exact catalogue descriptions, select an article, adjust quantities, approve/reject, and explicitly include additional components when appropriate.
- **Export:** Produce an OBO-styled technical BOQ using approved selections only. Pricing is not calculated.
- **Project management:** Create, reopen, and manually delete projects; retain project data in Supabase rather than relying on the Streamlit container filesystem.

## 2. User workflow

```text
Shared-password login
    |
    v
Projects dashboard <------------------------------+
    |                                              |
    +-- New project -> upload .xlsx -> processing  |
    |                   |                          |
    |                   +-> Stage 1 -> Stage 2     |
    |                              |               |
    +-- Existing project ---------+               |
                                   v               |
                           Engineer review         |
                           - Select article        |
                           - Read deviations       |
                           - Edit quantity/unit    |
                           - Include accessories   |
                           - Approve/reject        |
                                   |               |
                                   v               |
                         Download technical BOQ ---+
```

**Alternatives vs. components:** The primary article selector represents mutually exclusive alternatives. Additional components (such as connectors) are separate BOQ lines and require explicit engineer inclusion and quantity confirmation. An AI-suggested accessory is not automatically approved.

## 3. Architecture

Streamlit provides the interface **and** runs server-side Python. No separate FastAPI server or job queue is currently required.

```text
Browser
  -> Streamlit (frontend/app.py)
      -> engine/pipeline.py
          -> Stage 1 requirement extraction (OpenAI)
          -> Stage 2 article matching (OpenAI + local article index)
          -> local temporary processing files
      -> frontend/project_store.py
          -> frontend/supabase_storage.py
              -> Supabase PostgreSQL: project metadata and revisions
              -> Supabase private Storage bucket: enquiry and output files
      -> frontend/review_data.py: validated article descriptions/review model
      -> frontend/exporter.py: approved technical Excel BOQ
```

The **engineering engine remains independent of storage and UI**. The pipeline processes local file paths. On completion, the application persists generated files to Supabase. Reopening a project restores stored files locally for the existing review adapter without another OpenAI run.

### Repository map

```text
obo-boq-automation-poc/
├── frontend/
│   ├── app.py                  # Login, dashboard, upload, progress, review, export
│   ├── project_store.py        # Project lifecycle, review revisions, retention/deletion
│   ├── supabase_storage.py     # Supabase API integration
│   ├── review_data.py          # Stage 2 output -> review model, catalogue lookup
│   └── exporter.py             # Approved technical BOQ -> Excel template
├── engine/
│   ├── pipeline.py             # Orchestrates Stage 1 and Stage 2
│   ├── stage1/                 # Extraction functions, models, constants
│   ├── stage2/                 # Matching functions, models, constants
│   └── stage1.py               # Legacy/compatibility file; inspect before removing
├── supabase/
│   └── setup.sql               # Database schema and atomic review-revision function
├── data/
│   ├── obo_article_index.npz   # Controlled article index
│   └── boq_template.xlsx      # OBO workbook template
├── tests/                      # Unit, regression, export, and storage tests
├── run_pipeline.py             # Standalone pipeline test runner
├── requirements.txt
├── .env.example
└── .gitignore
```

**Generated enquiries and outputs are not source code** and must remain ignored by Git. Temporary working paths may be controlled by `OBO_STORAGE_ROOT`; see `project_store.py` for actual layout.

## 4. Data contracts and integrity

- Stage 1 produces structured requirements, extraction validation, and customer-source evidence.
- Stage 2 produces `stage2_offer_review.json`, `candidate_shortlists.json`, and `selected_systems.json` (plus supporting outputs).
- `review_data.py` resolves **article number, article type, description, and catalogue unit by exact article number** in `obo_article_index.npz`. Never reuse a different candidate's description.
- The original AI outputs remain separate from engineer-approved review decisions.
- Supabase Storage holds the uploaded enquiry and generated files. The `obo_projects` PostgreSQL table holds project metadata, status, counts, and review revision information. The database setup includes the `obo_save_review` function for revision-aware saves.
- Only approved primary selections and explicitly included components are exported. Unresolved, pending, or rejected requirements must not be silently included.

### Persistence lifecycle

1. **Create:** Save project metadata and uploaded enquiry; prepare a temporary local workspace.
2. **Process:** Execute the existing pipeline against local files.
3. **Complete:** Upload all required outputs to the private bucket, then mark the project complete. If persistence fails, do **not** mark it complete.
4. **Reopen:** Read project metadata, restore saved outputs and review state, and show the review UI without new model calls.
5. **Review:** Save decisions to Supabase using revision checks to prevent silent overwrites by another session.
6. **Delete:** Remove the project's objects and metadata. Verify both storage and database state after deletion.

Existing projects that were stored only on the previous ephemeral filesystem are **not automatically migrated**.

## 5. Local development

**Prerequisites:** Python 3.12 (recommended), Git, an OpenAI API key, an authorized OBO article index/template, and access to the configured Supabase project.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Set environment variables locally (or load them from a Git-ignored `.env` using your preferred local workflow):

```bash
export OPENAI_API_KEY='YOUR_OPENAI_KEY'
export APP_PASSWORD='YOUR_SHARED_PASSWORD'
export SUPABASE_URL='https://YOUR_PROJECT.supabase.co'
export SUPABASE_SECRET_KEY='YOUR_SERVER_SIDE_SECRET'
export SUPABASE_BUCKET='obo-projects'
export OBO_RETENTION_DAYS='5'
python -m streamlit run frontend/app.py
```

**Never commit actual credentials.** `.env.example` must contain placeholders only. The Supabase secret key is privileged and must never be exposed in browser-side code, logs, or downloads.

### Tests

```bash
python -m pytest tests
```

Run the Supabase-specific tests and at least one **live integration test** with a disposable project: create, process, approve, restart the app, reopen, export, and delete. Mocked tests alone do not establish that Supabase permissions or network calls work.

For standalone pipeline testing:

```bash
python run_pipeline.py \
  --enquiry path/to/customer_enquiry.xlsx \
  --index data/obo_article_index.npz \
  --output output/local-test
```

Check `python run_pipeline.py --help` if CLI flags change. Preserve regression fixtures from the original notebooks, including LG ladder retrieval, GKS-first preference, unresolved requirements, and quantity policy behavior.

## 6. Supabase setup

1. Create a Supabase project and a **private** Storage bucket named `obo-projects` (or use the configured bucket name).
2. In **SQL Editor**, run the repository's `supabase/setup.sql` to create the `obo_projects` metadata table and `obo_save_review` revision-aware function.
3. Confirm Row Level Security is enabled and no broad anonymous access policy has been added. The application uses a privileged **server-side** credential; restrict who can access or rotate it.
4. Obtain the Supabase project URL and server-side secret key (`sb_secret_...` on newer Supabase projects).
5. Configure `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, and `SUPABASE_BUCKET` in the app's server-side secrets.
6. Test upload, listing, review save, restart/reopen, deletion, and expired-project cleanup with disposable data.

The private bucket is **not** made public for the application. Do not embed the privileged key in client-side JavaScript. The Storage bucket and PostgreSQL metadata table are both required by the current integration.

## 7. Streamlit Community Cloud deployment

1. Use an approved **private GitHub repository**. Confirm that hosting the OBO article index and workbook template is permitted.
2. Deploy branch `main` with entry point `frontend/app.py`; keep `requirements.txt` at repository root.
3. Choose Python 3.12 if supported.
4. In **Manage app → Settings → Secrets**, configure:

```toml
OPENAI_API_KEY = "YOUR_OPENAI_KEY"
APP_PASSWORD = "YOUR_LONG_RANDOM_SHARED_PASSWORD"
SUPABASE_URL = "https://YOUR_PROJECT.supabase.co"
SUPABASE_SECRET_KEY = "YOUR_SERVER_SIDE_SECRET"
SUPABASE_BUCKET = "obo-projects"
OBO_RETENTION_DAYS = "5"
```

5. Push code changes to `main` to update the deployed application. Secrets are configured separately and should never be committed.
6. Test login, one real enquiry, progress, exact article descriptions, approvals, reopen after reboot, export, and deletion.

**Storage distinction:** Community Cloud's filesystem is ephemeral. Supabase preserves **completed and successfully uploaded** project data across Streamlit restarts. In-progress jobs still use local temporary files and can be interrupted by restarts or disconnections; there is no durable background queue or automatic job recovery.

## 8. Retention and deletion

- `OBO_RETENTION_DAYS=5` sets the intended retention period from project creation.
- Automatic cleanup is **best-effort** when authenticated users access the app. It is **not** an independently scheduled five-day deletion guarantee.
- Manual deletion removes the selected project's stored objects and metadata; verify results in both Supabase Storage and the `obo_projects` table.
- For guaranteed expiry, add a scheduled server-side cleanup task with logging, retries, and verification. Avoid running destructive cleanup with unrestricted object prefixes.
- Supabase backups, logs, and provider-level retention may follow separate policies; object deletion should not be represented as guaranteed erasure from every backup.

## 9. Security and privacy

- The shared application password is a **POC access gate**, not individual authentication. Engineers cannot be attributed to unique identities.
- Keep the GitHub repository private and review Community Cloud's own app-sharing settings; repository privacy does not automatically restrict the app URL.
- OpenAI and Supabase credentials are server-side secrets. Never print them or return them to the browser.
- Uploaded customer enquiries are sent to the OpenAI API for processing and stored in Supabase. Obtain appropriate organizational authorization and apply relevant data-handling requirements.
- Restrict access to the Supabase project dashboard and secret keys. Rotate a key if exposed.
- Use unique project identifiers, validate paths/prefixes, and test deletion isolation between projects.
- Project revision checks help avoid overwrites; this is not a complete multi-user audit trail.

## 10. Excel export behavior

The exporter reuses the original OBO workbook's cover, BOQ, and T&C worksheets, aiming to preserve header styles and fonts. It fills the project name, leaves the unknown customer address blank, and writes technical fields only:

| Customer Specification | Article type | Article No | OBO Description | Total Quantity |
|---|---|---|---|---|

Quantity units are retained. No pricing calculation is performed. The exporter includes approved main articles and explicitly approved additional components only.

The original workbook contains legacy drawing and Excel validation features that `openpyxl` may not preserve. **Pixel-identical template fidelity is not guaranteed.** Visually verify representative exported workbooks before issuing formal offers. Existing T&C wording is retained, not newly approved.

## 11. Safe maintenance and handover

1. **Preserve engineering behavior:** Keep Stage 1/2 prompts, retrieval, matching, and quantity rules unchanged during UI/storage-only work unless a tested engineering change is intended.
2. **Protect data contracts:** If Stage 2 JSON fields change, update the review adapter, exporter, and tests together.
3. **Verify catalogue identity:** Article number, type, description, and unit must refer to the same record.
4. **Protect review decisions:** Do not overwrite saved approvals when reloading AI results; retain revision checks.
5. **Test multi-article cases:** Distinguish alternative primary articles from additional components; never invent accessory quantities.
6. **Test persistence:** Create, complete, reopen after restart, edit, delete, and expire a project; test simultaneous edits.
7. **Test export:** Project name, blank address, styles, T&C, units, approved-only rows, and no prices.
8. **Keep secrets and customer data out of Git:** Inspect staged changes before every push.
9. **Document versions:** Record changes to catalogue/index, model configuration, storage schema, and export template.

## 12. Known limitations and roadmap

| Area | Current state | Future improvement |
|---|---|---|
| Input | `.xlsx` | PDF ingestion with source traceability |
| Authentication | Shared password | Individual login, authorization, audit identity |
| Project persistence | Supabase Storage + PostgreSQL metadata | Operational monitoring and recovery workflows |
| Retention | Cleanup on authenticated visits | Scheduled, auditable cleanup |
| Processing | In-process background thread | Durable job queue, retries, recovery |
| Review concurrency | Revision-aware saving | User-attributed edit history |
| Pricing | Not implemented | Approved price-list integration |
| Excel fidelity | Best-effort `openpyxl` | Automated workbook fidelity and visual QA |
| Engineering assurance | Human review required | Expanded regression fixtures and technical verification |

## 13. Ownership

Before handover, maintain a **private internal operations record** with the GitHub repository owner, Streamlit administrator, Supabase administrator, OpenAI project owner, catalogue/index update procedure, and approved retention/security policies. Do not place actual credentials in this README.
