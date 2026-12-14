import numpy as np
import pandas as pd

from sklearn.metrics import (
    classification_report,
    confusion_matrix
)

from mlcore_pipeline import load_pipeline
from dataset import CATEGORIES, load_dataset
from split import split_dataset


def evaluate(name, data, model):
    actual = data["category"].to_numpy()
    predicted, scores = model.predict_with_scores(data["text"])
    print(f"\n=== {name} ({len(data)}) ===")

    print(
        "Zero scores:",
        (scores == 0).sum()
    )

    print(
        "Correct:",
        (actual == predicted).sum(),
        "/",
        len(data)
    )

    print(
        classification_report(
            actual,
            predicted,
            labels=CATEGORIES,
            digits=4,
            zero_division=0
        )
    )

    matrix = confusion_matrix(
        actual,
        predicted,
        labels=CATEGORIES
    )

    table = pd.DataFrame(
        matrix,
        index=CATEGORIES,
        columns=CATEGORIES
    )

    print("Rows: actual | Columns: predicted")
    print(table.to_string())

    # Each pair includes mistakes in both directions.
    pairs = np.triu(matrix + matrix.T, k=1)
    if pairs.max() > 0:
        for i, j in np.argwhere(pairs == pairs.max()):
            print(f"Most confused: {CATEGORIES[i]} <-> {CATEGORIES[j]} "
                  f"({matrix[i, j]} + {matrix[j, i]})")

    errors = data[
        ["id", "category", "text"]
    ].copy()

    errors["predicted"] = predicted

    return errors.loc[actual != predicted]


def main():
    model = load_pipeline()
    train, validation, test = split_dataset(
        load_dataset()
    )

    evaluate("Train", train, model)

    evaluate("Validation", validation, model)

    errors = evaluate(
        "Manual test",
        test,
        model
    )

    print("\nManual test errors:", len(errors))

    print(
        errors[
            ["id", "category", "predicted"]
        ].to_string(index=False)
    )


if __name__ == "__main__":
    main()
