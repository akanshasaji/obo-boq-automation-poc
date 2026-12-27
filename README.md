# OBO BOQ Studio - Streamlit Community Cloud POC

### Problem Statement
OBO India's current Bill of Quantities (BOQ) preparation process involves manually interpreting customer enquiries, identifying suitable products from technical catalogues, mapping them to article numbers, and calculating required quantities and accessories.
The challenge is that customer specifications rarely map directly to catalogue products, requiring technical interpretation, product substitution decisions, compatibility checks, and application of OBO-specific engineering rules.

### Objective

Develop an AI-assisted solution that converts customer enquiries (Excel/PDF) into accurate, technically validated, article-level BOQs, including main products, accessories, quantities, and specification deviations, while reducing manual engineering effort.

## Run locally

```bash
python -m pip install -r requirements.txt
export OPENAI_API_KEY='your-key'
export APP_PASSWORD='your-long-random-password'
python -m streamlit run frontend/app.py
```

## Deploy

1. Push the repository to a **private** GitHub repository. Do not commit `output/`, `enquiries/`, credentials or generated customer BOQs.
2. Create a Streamlit Community Cloud app, select that repository, and use `frontend/app.py` as the entry point.
3. In app settings, configure secrets (TOML):

```toml
OPENAI_API_KEY = "YOUR_KEY"
APP_PASSWORD = "YOUR_LONG_RANDOM_SHARED_PASSWORD"
OBO_RETENTION_DAYS = "5"
```

4. Test with one sample enquiry and review the resource usage. Processing can take minutes and Community Cloud has resource limits.
5. Open an existing project and verify saved approvals. **Project history is temporary** and can disappear when the hosted container restarts, sleeps, or redeploys. Five-day cleanup occurs when authenticated users access the app, not on a guaranteed schedule.

## Data security

A shared password is only a lightweight POC gate. Users cannot be individually identified. Keep the repository private and restrict the URL to trusted engineers. The server calls OpenAI; never embed the API key in source code. The original uploaded Excel and generated JSON are saved temporarily on the host. Customer enquiries are sent to the OpenAI API for processing.

## Multiple article handling

Stage 2 `parts` and `straight_connectors` may contain several parts of a solution. The review dialog lets engineers explicitly include additional components and enter quantities. Alternatives in the article selector remain mutually exclusive. The exporter writes a separate BOQ row for each approved component.

## Export notes

The exporter keeps the original `BOQ` worksheet, header styles, and cover/T&C sheets, clears the sample customer's address and stale offer reference, and writes technical quantities only. The template contains legacy WMF images and data-validation extensions that `openpyxl` may remove; pixel-identical Excel fidelity is **not guaranteed**. The template's existing general commercial terms are not a newly approved price offer.
