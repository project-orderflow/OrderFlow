import joblib
import numpy as np
import pandas as pd

from sklearn.metrics import (
    classification_report,
    confusion_matrix
)

from core import MODEL_DIR, run_core
from dataset import CATEGORIES, load_dataset
from split import split_dataset

def evaluate(name, data, vectorizer):
    X = vectorizer.transform(data["text"])

    actual = data["category"].to_numpy()

    scores = run_core(X)

    predicted = np.asarray(CATEGORIES)[
        scores.argmax(axis=1)
    ]
    print(f"\n=== {name} ({len(data)}) ===")

    print(
        "Empty rows:",
        (X.getnnz(axis=1) == 0).sum()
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

    errors = data[
        ["id", "category", "text"]
    ].copy()

    errors["predicted"] = predicted

    return errors.loc[actual != predicted]

def main():
    vectorizer = joblib.load(
        MODEL_DIR / "tfidf.joblib"
    )

    train, validation, test = split_dataset(
        load_dataset()
    )

    evaluate("Train", train, vectorizer)

    evaluate("Validation", validation, vectorizer)

    errors = evaluate(
        "Manual test",
        test,
        vectorizer
    )

    print("\nManual test errors:", len(errors))

    print(
        errors[
            ["id", "category", "predicted"]
        ].to_string(index=False)
    )


if __name__ == "__main__":
    main()