# Ledgerly

Ledgerly is a Streamlit accounts-payable demo that extracts invoice fields with
Gemini, validates them against vendor and purchase-order master data, and keeps
a local invoice history.

## Requirements

- Python 3.11 or newer
- A Gemini API key for live invoice extraction

## Run locally

1. Create and activate a virtual environment:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

2. Install the pinned dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Create `.streamlit/secrets.toml` and add your key:

   ```toml
   GEMINI_API_KEY = "your-gemini-api-key"
   ```

   Keep this file private. It is excluded by `.gitignore`.

4. Start Ledgerly:

   ```powershell
   streamlit run app.py
   ```

The app reads the vendor and purchase-order master data from
`data/vendors.csv` and `data/purchase_orders.csv`.

## Deploy to Streamlit Community Cloud

1. Put the application source, `requirements.txt`, `.streamlit/config.toml`,
   and the two master-data CSV files in a GitHub repository.
2. In Streamlit Community Cloud, create an app for that repository and select
   `app.py` as the app file.
3. In the app's **Settings → Secrets**, add:

   ```toml
   GEMINI_API_KEY = "your-gemini-api-key"
   ```

   Do not upload `.streamlit/secrets.toml` or commit API keys. Community Cloud
   supplies configured secrets through `st.secrets`.
4. Use a Streamlit-supported Python runtime version 3.11 or newer, as required
   by the pinned dependencies.

## Invoice history and demo limitations

Invoice decisions are stored in `data/invoice_history.json`. If the file is
absent, Ledgerly starts with an empty history and creates it when a decision is
recorded. The history file is ignored by Git because it can contain invoice
data.

File-based history is adequate for a single-user demonstration, but Community
Cloud's local filesystem is not durable storage: records may be lost when the
app restarts or is redeployed. This is not suitable as a production audit
store. No database is configured.

## Run tests

```powershell
python -m unittest test_invoice_validator test_invoice_validator_rules test_invoice_extractor test_invoice_workflow test_invoice_app
```
