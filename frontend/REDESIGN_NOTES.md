# OBO Streamlit redesign (POC)

Replace the existing `frontend/app.py` with this version; retain your existing `frontend/review_data.py` and `frontend/exporter.py`.

From repository root:

```bash
python -m pip install streamlit pandas openpyxl
export APP_PASSWORD='your-shared-password'
python -m streamlit run frontend/app.py
```

Three views: Create project -> Processing -> Review and export. The create-project view saves uploaded enquiries under `enquiries/<project>-<random-id>/customer_enquiry.xlsx` and calls the **existing** `engine.pipeline.run_pipeline` with the index `data/obo_article_index.npz`. Results go to `output/<project>-<random-id>/`. The processing screen polls the worker's thread-safe queue and displays real stage messages. The review screen uses compact cards with an article-selection dialog, technical reasoning expander, quantity editor and approval decision. The export uses the existing five-column technical BOQ exporter.

For no-cost UI testing, open 'Use saved results instead' on the project view and enter `output/example1`.

## POC limitations

- Session-only state: page/server restarts may lose approvals. Running threads are not durable jobs.
- Shared-password authentication is a lightweight access gate, not production-grade identity management.
- A candidate appearing in retrieval does not imply technical compliance. Engineers must check deviations.
- Unresolved rows can only be approved if they have a candidate in the saved shortlist; otherwise remain unresolved.
- Export uses openpyxl and may not preserve every unsupported drawing/validation extension in the original template.
- `st.fragment(run_every='1s')` and `st.dialog` require a recent Streamlit version.
