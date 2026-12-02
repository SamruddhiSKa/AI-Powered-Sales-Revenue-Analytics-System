import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = PROJECT_ROOT / "data" / "external" / "online_retail.xlsx"
DEFAULT_PROCESSED_DIR = PROJECT_ROOT / "data" / "processed" / "real_retail"
DEFAULT_REPORT_DIR = PROJECT_ROOT / "reports" / "real_data"
SEED = 42
FEATURE_COLUMNS = [
    "Num_Orders",
    "Avg_Order_Value",
    "Recency_Days",
    "Avg_Units_Per_Order",
]
SOURCE_COLUMNS = [
    "InvoiceNo",
    "StockCode",
    "Description",
    "Quantity",
    "InvoiceDate",
    "UnitPrice",
    "CustomerID",
    "Country",
]


def read_source(path):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(
            f"Dataset not found: {path}. Run `python -m src.download_uci_data` first "
            "or pass an existing UCI-schema CSV/XLSX with --input."
        )
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path)
    if path.suffix.lower() in {".xlsx", ".xls"}:
        return pd.read_excel(path)
    raise ValueError("Input must be a CSV or Excel workbook.")


def normalize_transactions(raw):
    missing_columns = sorted(set(SOURCE_COLUMNS) - set(raw.columns))
    if missing_columns:
        raise ValueError(
            "Input is missing required UCI Online Retail columns: "
            + ", ".join(missing_columns)
        )

    original_rows = len(raw)
    duplicate_mask = raw.duplicated()
    rows = raw.loc[~duplicate_mask, SOURCE_COLUMNS].copy()
    rows = rows.rename(
        columns={
            "InvoiceNo": "order_id",
            "StockCode": "product_id",
            "Description": "description",
            "Quantity": "quantity",
            "InvoiceDate": "order_datetime",
            "UnitPrice": "unit_price",
            "CustomerID": "customer_id",
            "Country": "country",
        }
    )

    rows["order_id"] = rows["order_id"].astype("string").str.strip()
    rows["product_id"] = rows["product_id"].astype("string").str.strip()
    rows["customer_id"] = (
        rows["customer_id"]
        .astype("string")
        .str.strip()
        .str.replace(r"\.0$", "", regex=True)
    )
    rows["quantity"] = pd.to_numeric(rows["quantity"], errors="coerce")
    rows["unit_price"] = pd.to_numeric(rows["unit_price"], errors="coerce")
    rows["order_datetime"] = pd.to_datetime(rows["order_datetime"], errors="coerce")

    missing_customer_mask = rows["customer_id"].isna() | rows["customer_id"].eq("")
    valid_mask = (
        rows["order_id"].notna()
        & rows["order_id"].ne("")
        & rows["product_id"].notna()
        & rows["product_id"].ne("")
        & rows["quantity"].notna()
        & rows["quantity"].ne(0)
        & rows["unit_price"].notna()
        & rows["unit_price"].ge(0)
        & rows["order_datetime"].notna()
    )
    invalid_rows = int((~valid_mask & ~missing_customer_mask).sum())
    keep_mask = valid_mask & ~missing_customer_mask
    rows = rows.loc[keep_mask].copy()
    rows["is_cancellation"] = rows["order_id"].str.upper().str.startswith("C")
    rows["line_revenue"] = rows["quantity"] * rows["unit_price"]

    log = pd.DataFrame(
        [
            ("source_rows", original_rows),
            ("exact_duplicates_removed", int(duplicate_mask.sum())),
            ("rows_without_customer_id_removed", int(missing_customer_mask.sum())),
            ("other_invalid_rows_removed", invalid_rows),
            ("retained_rows", len(rows)),
            ("cancellation_invoice_rows_retained", int(rows["is_cancellation"].sum())),
            ("negative_quantity_rows_retained", int(rows["quantity"].lt(0).sum())),
        ],
        columns=["metric", "count"],
    )
    return rows.reset_index(drop=True), log


def build_customer_features(transactions, snapshot_date=None):
    if transactions.empty:
        raise ValueError("No valid customer transactions remain after cleaning.")

    snapshot = (
        pd.Timestamp(snapshot_date)
        if snapshot_date is not None
        else transactions["order_datetime"].max().normalize() + pd.Timedelta(days=1)
    )
    sales_mask = (
        transactions["quantity"].gt(0)
        & transactions["unit_price"].gt(0)
        & ~transactions["is_cancellation"]
    )
    sales = transactions.loc[sales_mask].copy()
    if sales.empty:
        raise ValueError("No positive, non-cancellation purchases are available.")

    order_units = sales.groupby(["customer_id", "order_id"], as_index=False).agg(
        order_units=("quantity", "sum"),
        order_revenue=("line_revenue", "sum"),
        order_datetime=("order_datetime", "max"),
    )
    features = order_units.groupby("customer_id").agg(
        Num_Orders=("order_id", "nunique"),
        Gross_Revenue=("order_revenue", "sum"),
        Avg_Units_Per_Order=("order_units", "mean"),
        Last_Purchase=("order_datetime", "max"),
    )
    features["Avg_Order_Value"] = features["Gross_Revenue"] / features["Num_Orders"]
    features["Recency_Days"] = (
        snapshot - features["Last_Purchase"]
    ).dt.days.clip(lower=0)

    customer_net = transactions.groupby("customer_id")["line_revenue"].sum()
    negative_amounts = transactions.loc[
        transactions["quantity"].lt(0)
    ].groupby("customer_id")["line_revenue"].sum()
    features["Net_Revenue"] = customer_net
    features["Refund_Value"] = -negative_amounts
    features["Refund_Value"] = features["Refund_Value"].fillna(0).clip(lower=0)
    return features.reset_index()


def _scaled_features(features):
    matrix = features[FEATURE_COLUMNS].astype(float).copy()
    for column in FEATURE_COLUMNS:
        if matrix[column].lt(0).any():
            raise ValueError(f"Clustering feature {column} contains negative values.")
        matrix[column] = np.log1p(matrix[column])
    scaler = StandardScaler()
    return scaler.fit_transform(matrix)


def select_clusters(features):
    if len(features) < 3:
        raise ValueError("At least three customers are required for clustering.")
    scaled = _scaled_features(features)
    max_k = min(8, len(features) - 1)
    results = []
    for k in range(2, max_k + 1):
        model = KMeans(n_clusters=k, n_init=20, random_state=SEED)
        labels = model.fit_predict(scaled)
        sample_size = min(10_000, len(scaled))
        score = silhouette_score(
            scaled,
            labels,
            sample_size=sample_size if sample_size < len(scaled) else None,
            random_state=SEED,
        )
        results.append(
            {
                "k": k,
                "inertia": float(model.inertia_),
                "silhouette": float(score),
            }
        )

    selection = pd.DataFrame(results)
    best_k = int(selection.loc[selection["silhouette"].idxmax(), "k"])
    model = KMeans(n_clusters=best_k, n_init=20, random_state=SEED)
    labels = model.fit_predict(scaled)
    return labels, selection, best_k


def _segment_profile(features, labels):
    segmented = features.copy()
    segmented["cluster"] = [f"Cluster_{label}" for label in labels]
    profile = segmented.groupby("cluster", as_index=False).agg(
        customers=("customer_id", "size"),
        net_revenue=("Net_Revenue", "sum"),
        gross_revenue=("Gross_Revenue", "sum"),
        refund_value=("Refund_Value", "sum"),
        mean_orders=("Num_Orders", "mean"),
        mean_order_value=("Avg_Order_Value", "mean"),
        mean_recency_days=("Recency_Days", "mean"),
        mean_units_per_order=("Avg_Units_Per_Order", "mean"),
    )
    profile["customer_share_pct"] = (
        profile["customers"] / profile["customers"].sum() * 100
    )
    total_net = profile["net_revenue"].sum()
    profile["net_revenue_share_pct"] = (
        profile["net_revenue"] / total_net * 100 if total_net != 0 else np.nan
    )
    return segmented, profile


def future_period_validation(transactions, horizon_days=90):
    latest = transactions["order_datetime"].max()
    cutoff = latest - pd.Timedelta(days=horizon_days)
    history = transactions.loc[transactions["order_datetime"] < cutoff]
    future = transactions.loc[transactions["order_datetime"] >= cutoff]
    historical_features = build_customer_features(history, snapshot_date=cutoff)
    labels, _, validation_k = select_clusters(historical_features)
    customer_outcomes = historical_features[["customer_id"]].copy()
    customer_outcomes["cluster"] = [f"Cluster_{label}" for label in labels]

    future_sales = future.loc[
        future["quantity"].gt(0)
        & future["unit_price"].gt(0)
        & ~future["is_cancellation"]
    ]
    future_orders = future_sales.groupby("customer_id")["order_id"].nunique()
    future_net = future.groupby("customer_id")["line_revenue"].sum()
    customer_outcomes["future_orders"] = (
        customer_outcomes["customer_id"].map(future_orders).fillna(0)
    )
    customer_outcomes["future_net_revenue"] = (
        customer_outcomes["customer_id"].map(future_net).fillna(0)
    )
    customer_outcomes["repeated_purchase"] = customer_outcomes["future_orders"].gt(0)

    result = customer_outcomes.groupby("cluster", as_index=False).agg(
        historical_customers=("customer_id", "size"),
        future_repeat_purchase_rate=("repeated_purchase", "mean"),
        mean_future_net_revenue=("future_net_revenue", "mean"),
        median_future_net_revenue=("future_net_revenue", "median"),
        total_future_net_revenue=("future_net_revenue", "sum"),
    )
    result["future_repeat_purchase_rate_pct"] = (
        result.pop("future_repeat_purchase_rate") * 100
    )
    result.insert(1, "horizon_days", horizon_days)
    return result, cutoff, validation_k


def run_pipeline(
    input_path=DEFAULT_INPUT,
    processed_dir=DEFAULT_PROCESSED_DIR,
    report_dir=DEFAULT_REPORT_DIR,
):
    input_path = Path(input_path)
    processed_dir = Path(processed_dir)
    report_dir = Path(report_dir)
    raw = read_source(input_path)
    transactions, cleaning_log = normalize_transactions(raw)
    customer_features = build_customer_features(transactions)
    labels, k_selection, best_k = select_clusters(customer_features)
    customer_segments, segment_profile = _segment_profile(customer_features, labels)
    future_validation, cutoff, validation_k = future_period_validation(transactions)

    processed_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)
    customer_segments[["customer_id", "cluster"]].to_csv(
        processed_dir / "customer_segments.csv", index=False
    )
    cleaning_log.to_csv(report_dir / "cleaning_log.csv", index=False)
    k_selection.to_csv(report_dir / "k_selection.csv", index=False)
    segment_profile.to_csv(report_dir / "segment_profile.csv", index=False)
    future_validation.to_csv(report_dir / "future_validation.csv", index=False)

    summary = {
        "source_dataset": (
            "UCI Online Retail"
            if input_path.resolve() == DEFAULT_INPUT.resolve()
            else "Provided UCI-schema export"
        ),
        "retained_transaction_rows": int(len(transactions)),
        "customers_segmented": int(len(customer_features)),
        "date_start": str(transactions["order_datetime"].min().date()),
        "date_end": str(transactions["order_datetime"].max().date()),
        "selected_k_by_silhouette": best_k,
        "future_validation_cutoff": str(cutoff.date()),
        "future_validation_horizon_days": 90,
        "future_validation_selected_k": validation_k,
        "profitability_available": False,
    }
    (report_dir / "run_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary


def main():
    parser = argparse.ArgumentParser(
        description="Clean and segment customers from real UCI Online Retail data."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--processed-dir", type=Path, default=DEFAULT_PROCESSED_DIR)
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    args = parser.parse_args()
    summary = run_pipeline(args.input, args.processed_dir, args.report_dir)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
