import pandas as pd

from dataset import (
    CATEGORIES,
    RAW_DIR,
    REQUIRED_COLUMNS,
    load_dataset,
    validate_dataset,
)
from tokenizer import normalize, tokenize


CHALLENGE_PATH = RAW_DIR.parent / "eval" / "challenge.csv"

DIFFICULTIES = ("typo", "short", "multi_intent", "informal")

PER_GROUP = 5


def validate_challenge(
    challenge: pd.DataFrame,
    base: pd.DataFrame,
) -> pd.DataFrame:

    expected_columns = REQUIRED_COLUMNS | {"difficulty"}

    if set(challenge.columns) != expected_columns:
        raise ValueError("Unexpected challenge columns")

    if not challenge["difficulty"].isin(DIFFICULTIES).all():
        raise ValueError("Missing or unknown difficulty")

    validate_dataset(base)

    common = challenge.drop(columns="difficulty")

    combined = pd.concat([base, common], ignore_index=True)

    validate_dataset(combined)

    generated = challenge["source"].eq("generated")

    if not generated.all() or not challenge["is_synthetic"].all():
        raise ValueError("Expected generated synthetic examples")

    keys = challenge["text"].map(normalize)
    base_keys = base["text"].map(normalize)

    invalid = keys.eq("") | keys.duplicated(keep=False) | keys.isin(base_keys)

    if invalid.any():
        ids = challenge.loc[invalid, "id"].tolist()

        raise ValueError(
            f"Empty or repeated normalized texts for IDs {ids}"
        )

    short = challenge["difficulty"].eq("short")

    lengths = challenge.loc[short, "text"].map(tokenize).map(len)

    if lengths.gt(3).any():
        raise ValueError("Short messages must contain at most 3 tokens")

    table = pd.crosstab(
        challenge["category"],
        challenge["difficulty"]
    )

    table = table.reindex(
        index=CATEGORIES,
        columns=DIFFICULTIES,
        fill_value=0
    )

    if table.ne(PER_GROUP).any().any():
        raise ValueError(
            f"Expected {PER_GROUP} examples per group\n{table}"
        )

    return table


if __name__ == "__main__":
    data = pd.read_csv(CHALLENGE_PATH)

    coverage = validate_challenge(data, load_dataset())

    print(coverage.to_string())

    print(f"Challenge validation passed: {len(data)} rows")