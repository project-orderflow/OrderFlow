import pandas as pd

from dataset import CATEGORIES, load_dataset
from split import split_dataset

def build_balance(data: pd.DataFrame) -> pd.DataFrame:
    train, validation, test = split_dataset(data)

    splits = {
        'Train': train,
        'Validation': validation,
        'Test': test
    }

    table = pd.DataFrame(index = CATEGORIES)
    table.index.name = "Category"

    for name, part in splits.items():
        counts = part["category"].value_counts()
        table[name] = counts.reindex(CATEGORIES, fill_value=0)

    table["Total"] = table.sum(axis=1)

    return table

if __name__ == "__main__":
    balance = build_balance(load_dataset())

    print(balance.to_string())

    print("\nSplit sizes")
    print(balance.sum().to_string())