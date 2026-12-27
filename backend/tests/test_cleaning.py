import numpy as np
import pandas as pd

from services.cleaning_service import clean_data


def test_cleaning_pipeline():
    df = pd.DataFrame({
        " Order Date ": ["2025-01-01", "2025-01-02", "2025-01-02", None],
        "Revenue (₹)": ["₹1,200", "₹300", "₹300", "unknown"],
        "Region": ["North", " South ", " South ", None],
        "Empty": [np.nan, np.nan, np.nan, np.nan],
    })
    cleaned, report = clean_data(df)

    assert list(cleaned.columns) == ["order_date", "revenue", "region"]
    assert report["duplicates_removed"] == 1
    assert report["columns_dropped"] == ["empty"]
    assert report["date_columns_detected"] == ["order_date"]
    # currency text became numbers, the missing value got the median of 1200 and 300
    assert pd.api.types.is_numeric_dtype(cleaned["revenue"])
    assert cleaned["revenue"].tolist() == [1200.0, 300.0, 750.0]
    assert cleaned["region"].tolist() == ["North", "South", "Unknown"]
    assert report["nulls_filled"]["revenue"] == 1


def test_column_names_are_clean_and_unique():
    df = pd.DataFrame([[1, 2, 3, 4]], columns=["Sales", "sales ", "2024 Target", "Profit %"])
    cleaned, _ = clean_data(df)
    assert list(cleaned.columns) == ["sales", "sales_2", "col_2024_target", "profit"]
