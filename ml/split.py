import pandas as pd
from sklearn.model_selection import train_test_split

from dataset import load_dataset, validate_dataset


SEED = 42

def split_dataset(data: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:

    validate_dataset(data)

    generated = data.loc[
        data["source"] == "generated"
    ].sort_values("id")

    test = data.loc[
        data["source"] == "manual"
    ].sort_values("id")

    train, validation = train_test_split(
        generated,
        test_size=0.2,
        random_state=SEED,
        stratify=generated["category"],
    )

    combined = pd.concat([train, validation, test])

    if test.empty or len(combined) != len(data):
        raise ValueError("Empty test set or unassigned rows")

    if not combined["id"].is_unique or not combined["text"].is_unique:
        raise ValueError("Duplicate IDs or texts across splits")
    return train, validation, test

def describe_split(name: str, df: pd.DataFrame) -> None:
    lengths = df["text"].str.len()

    print(f"\n{name}: {len(df)} rows")

    print(
        f"Characters: min={lengths.min()}, "
        f"mean={lengths.mean():.1f}, "
        f"max={lengths.max()}"
    )

    print(df["category"].value_counts().sort_index())

if __name__ == "__main__":
    train, validation, test = split_dataset(load_dataset())

    describe_split("Train", train)
    describe_split("Validation", validation)
    describe_split("Test", test)