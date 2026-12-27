# OBO BOQ Studio — Supabase persistence patch

Copy `frontend/app.py`, `frontend/project_store.py`, and `frontend/supabase_storage.py` into your existing project's `frontend/` directory. Copy `tests/test_supabase_store.py` into `tests/`. **Do not replace the existing Stage 1, Stage 2, review_data.py or exporter.py.**

## One-time setup (required)

1. In Supabase **SQL Editor**, run `supabase/setup.sql`. This creates the `obo_projects` table and atomic `obo_save_review` function. The table has RLS enabled with no anonymous access policy.
2. Keep the existing `obo-projects` Storage bucket **private**.
3. In Streamlit Community Cloud secrets, configure `SUPABASE_URL`, `SUPABASE_SECRET_KEY` (the `sb_secret_...` server-side key), `SUPABASE_BUCKET="obo-projects"`, plus existing `OPENAI_API_KEY`, `APP_PASSWORD`, and `OBO_RETENTION_DAYS="5"`.
4. For local testing, set the same values as environment variables. Never commit them.
5. Run `python -m pytest tests/test_supabase_store.py`, then `python -m streamlit run frontend/app.py`.

This implementation uses Python's standard-library HTTP client, so **no new dependency** is required in `requirements.txt`.

## What changed

- New projects are registered in Supabase; their original uploaded enquiry is stored in the private bucket.
- The existing pipeline still runs on local scratch files. After completion, all generated files under the project output folder are uploaded to Supabase, then the project is marked complete.
- Opening an existing project restores the saved output files from Supabase before invoking the existing review adapter.
- Review decisions are saved as JSON in the Postgres project row with an **atomic revision check**. Concurrent saves based on stale revisions fail instead of overwriting silently.
- Manual deletion removes bucket objects and then metadata. Five-day cleanup remains best-effort when the application is accessed.

## Limitations and precautions

- **Existing local-only projects are not migrated.** Newly created projects will be persistent. Export old projects first if needed.
- Temporary local scratch files may remain until the Community Cloud container restarts. They are not the authoritative project history.
- If the Streamlit process dies while a job is running, it may remain in `processing` status; an operational recovery/timeout workflow is not included in this POC.
- No scheduled cleanup is included; five-day cleanup is triggered by authenticated app usage.
- Do not push this patch until the Supabase SQL setup has succeeded and local tests pass.
- The privileged Supabase key must never appear in logs, source control, browser code, or downloaded files.
- Verify your organization's data-handling and residency requirements before uploading customer enquiries to the chosen Supabase region.
