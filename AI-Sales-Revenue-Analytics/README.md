# RetailX: Real Retail Customer Segmentation

The primary workflow now analyzes the **UCI Online Retail** transaction dataset, a real historical transaction dataset from a UK online retailer. It is licensed under **CC BY 4.0**. Cite it as: Chen, D. (2015). *Online Retail* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5BW33.

This is a public-data analytics prototype, not a live connection to a retailer. It does not contain cost data, so it cannot calculate profit or margin. Its retrospective validation is not a controlled experiment and does not prove that marketing actions cause revenue changes.

## Run the real-data workflow

From the repository root, enter the project directory first:

```powershell
Set-Location AI-Sales-Revenue-Analytics
```

Install the pinned dependencies:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Download the source workbook if it is not already present, then run the pipeline:

```powershell
python -m src.download_uci_data
python -m src.real_pipeline
```

The downloader saves `data/external/online_retail.xlsx`. Both the source data and customer-level outputs are ignored by Git. The pipeline writes customer-level cluster assignments under `data/processed/real_retail/` and aggregate reports under `reports/real_data/`.

To analyze a local CSV or Excel export with the same UCI column names, pass its path:

```powershell
python -m src.real_pipeline --input path\to\transactions.xlsx
```

## What the real workflow does

1. Loads the public transaction workbook (or a CSV/XLSX with the UCI schema).
2. Removes exact duplicate rows, rows without a customer ID, malformed dates/numbers, zero quantities, and negative unit prices. It retains negative-quantity cancellation/refund lines.
3. Calculates positive-purchase order metrics separately from net revenue. Cancellation/refund line amounts reduce net revenue; the data has no cost or discount fields, so profit and margin are unavailable.
4. Builds customer features and selects a K-Means cluster count from `k=2..8` by silhouette score. The workflow does not use or create synthetic “latent type” labels.
5. Reports segment profiles and evaluates historical segments against repeat purchase and net revenue in the final 90 days of the dataset. The holdout period chooses its own cluster count, reported separately. This is retrospective association only; validating campaign impact requires a controlled campaign or other causal design.
6. Keeps raw data and customer-level assignments out of Git. The aggregate reports do not include customer IDs.

Generated reports include `cleaning_log.csv`, `k_selection.csv`, `segment_profile.csv`, `future_validation.csv`, and `run_summary.json`.

## Synthetic demo

The original reproducible synthetic-data experiment remains available separately:

```powershell
python src/generate_data.py --out-dir v2/data/raw
python v2/run_v2.py
```

That workflow intentionally generates latent behavior labels for evaluation; its scores are not results from the real UCI data.

## Tests

```powershell
python -m unittest discover -s tests -v
```
