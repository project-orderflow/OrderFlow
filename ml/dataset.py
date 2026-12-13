from pathlib import Path
import pandas as pd

RAW_DIR = Path(__file__).resolve().parent / "data" / "raw"

REQUIRED_COLUMNS = {
    "id", "text", "category", "priority", "source", "is_synthetic"
}

CATEGORIES = (
    "PAYMENT",
    "DELIVERY",
    "RETURN",
    "PRODUCT",
    "ACCOUNT",
    "OTHER",
)

ALLOWED_VALUES = {
    "category": set(CATEGORIES),
    "priority": {"low", "normal", "high", "urgent"},
    "source": {"generated", "manual", "real"}
}

def load_dataset() -> pd.DataFrame:
    generated = pd.read_csv(RAW_DIR / "generated.csv")
    manual = pd.read_csv(RAW_DIR / "manual.csv")
    return pd.concat([generated, manual], ignore_index=True)

def validate_dataset(df: pd.DataFrame) -> None:

    if set(df.columns) != REQUIRED_COLUMNS:
        raise ValueError(
            f"Unexpected columns: {df.columns.tolist()}"
        )

    for column in df.columns:
        missing = df[column].isna()
        if missing.any():
            ids = df.loc[missing, "id"].tolist()

            raise ValueError(
                f"Missing values in '{column}' for ID {ids}"
            )

    if not pd.api.types.is_integer_dtype(df["id"]):
        raise ValueError("ID must be an integer")

    if not pd.api.types.is_bool_dtype(df["is_synthetic"]):
        raise ValueError("is_synthetic must be boolean")

    if not pd.api.types.is_string_dtype(df["text"]):
        raise ValueError("Text must contain strings")

    for column in ("id", "text"):
        duplicates = df[column].duplicated(keep=False)

        if duplicates.any():
            ids = df.loc[duplicates, "id"].tolist()

            raise ValueError(
                f"Duplicate {column} for IDs {ids}"
            )

    blank = df["text"].str.strip().eq("")

    if blank.any():
        ids = df.loc[blank, "id"].tolist()

        raise ValueError(
            f"Blank text for IDs {ids}"
        )

    for column, allowed in ALLOWED_VALUES.items():
        invalid = ~df[column].isin(allowed)

        if invalid.any():
            ids = df.loc[invalid, "id"].tolist()

            raise ValueError(
                f"Invalid {column} for IDs {ids}"
            )

    if len(df) < 300:
        raise ValueError(
            f"Expected at least 300 rows, got {len(df)}"
        )

if __name__ == "__main__":
    data = load_dataset()

    print("Dataset loaded successfully.")
    print(f"Rows: {len(data)}")
    print(f"Columns: {len(data.columns)}")

    validate_dataset(data)

    print("Dataset validation passed.")

    print("\nCategory distribution:")
    print(data["category"].value_counts())

    print("\nSource distribution:")
    print(data["source"].value_counts())