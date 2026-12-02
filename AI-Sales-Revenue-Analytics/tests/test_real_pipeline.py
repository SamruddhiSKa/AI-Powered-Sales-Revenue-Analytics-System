import unittest

import pandas as pd

from src.real_pipeline import (
    build_customer_features,
    future_period_validation,
    normalize_transactions,
)


class RealPipelineTests(unittest.TestCase):
    def test_normalization_keeps_cancellations_and_removes_invalid_rows(self):
        raw = pd.DataFrame(
            [
                ["10001", "P1", "Item", 2, "2011-01-01", 10.0, 12345.0, "UK"],
                ["10001", "P1", "Item", 2, "2011-01-01", 10.0, 12345.0, "UK"],
                ["C10002", "P1", "Item", -2, "2011-01-02", 10.0, 12345.0, "UK"],
                ["10003", "P2", "Item", 1, "not-a-date", 5.0, 12345.0, "UK"],
                ["10004", "P3", "Item", 1, "2011-01-03", 5.0, None, "UK"],
            ],
            columns=[
                "InvoiceNo",
                "StockCode",
                "Description",
                "Quantity",
                "InvoiceDate",
                "UnitPrice",
                "CustomerID",
                "Country",
            ],
        )

        transactions, log = normalize_transactions(raw)

        self.assertEqual(len(transactions), 2)
        self.assertEqual(transactions["customer_id"].tolist(), ["12345", "12345"])
        self.assertEqual(int(transactions["is_cancellation"].sum()), 1)
        counts = log.set_index("metric")["count"]
        self.assertEqual(counts["exact_duplicates_removed"], 1)
        self.assertEqual(counts["rows_without_customer_id_removed"], 1)
        self.assertEqual(counts["other_invalid_rows_removed"], 1)

    def test_customer_features_net_cancellations_but_order_metrics_use_sales(self):
        raw = pd.DataFrame(
            [
                ["10001", "P1", "Item", 2, "2011-01-01", 10.0, 12345, "UK"],
                ["C10002", "P1", "Item", -1, "2011-01-02", 10.0, 12345, "UK"],
            ],
            columns=[
                "InvoiceNo",
                "StockCode",
                "Description",
                "Quantity",
                "InvoiceDate",
                "UnitPrice",
                "CustomerID",
                "Country",
            ],
        )
        transactions, _ = normalize_transactions(raw)

        features = build_customer_features(
            transactions, snapshot_date=pd.Timestamp("2011-01-03")
        ).iloc[0]

        self.assertEqual(features["Num_Orders"], 1)
        self.assertEqual(features["Gross_Revenue"], 20.0)
        self.assertEqual(features["Net_Revenue"], 10.0)
        self.assertEqual(features["Refund_Value"], 10.0)
        self.assertEqual(features["Avg_Units_Per_Order"], 2.0)
        self.assertEqual(features["Recency_Days"], 2)

    def test_future_validation_returns_aggregates_without_customer_ids(self):
        rows = []
        for customer in range(1, 13):
            rows.append(
                [
                    f"{10000 + customer}",
                    "P1",
                    "Item",
                    customer % 3 + 1,
                    "2011-01-01",
                    10.0 + customer,
                    customer,
                    "UK",
                ]
            )
            if customer % 2 == 0:
                rows.append(
                    [
                        f"{20000 + customer}",
                        "P1",
                        "Item",
                        1,
                        "2011-04-15",
                        12.0,
                        customer,
                        "UK",
                    ]
                )
        raw = pd.DataFrame(
            rows,
            columns=[
                "InvoiceNo",
                "StockCode",
                "Description",
                "Quantity",
                "InvoiceDate",
                "UnitPrice",
                "CustomerID",
                "Country",
            ],
        )
        transactions, _ = normalize_transactions(raw)

        validation, cutoff, validation_k = future_period_validation(
            transactions, horizon_days=90
        )

        self.assertGreaterEqual(cutoff, pd.Timestamp("2011-01-01"))
        self.assertEqual(validation["historical_customers"].sum(), 12)
        self.assertEqual(len(validation), validation_k)
        self.assertNotIn("customer_id", validation.columns)
        self.assertTrue(validation["future_repeat_purchase_rate_pct"].between(0, 100).all())


if __name__ == "__main__":
    unittest.main()
