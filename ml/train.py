from time import perf_counter

import joblib
import numpy as np
from sklearn.metrics import accuracy_score, f1_score

from core import MODEL_DIR, run_core
from dataset import CATEGORIES, load_dataset
from features import make_vectorizer
from split import SEED, split_dataset

def train(output=MODEL_DIR):
    train_set, validation, _ = split_dataset(
        load_dataset()
    )

    vectorizer = make_vectorizer("char")

    X_train = vectorizer.fit_transform(
        train_set["text"]
    )

    X_val = vectorizer.transform(
        validation["text"]
    )

    y_train = train_set["category"]
    y_val = validation["category"]

    print("Train:", X_train.shape)
    print("Validation:", X_val.shape)
    print("Training MLcore...", flush=True)

    start = perf_counter()

    run_core(
        X_train,
        labels=y_train,
        directory=output,
        hidden=32,
        epochs=50,
        seed=SEED,
    )

    print(
        f"Training time: {perf_counter() - start:.1f} s"
    )

    scores = run_core(
        X_val,
        directory=output
    )

    predicted = np.asarray(CATEGORIES)[
        scores.argmax(axis=1)
    ]

    accuracy = accuracy_score(
        y_val,
        predicted
    )

    macro_f1 = f1_score(
        y_val,
        predicted,
        labels=CATEGORIES,
        average="macro",
        zero_division=0
    )

    print(f"Validation accuracy: {accuracy:.2%}")
    print(f"Validation macro F1: {macro_f1:.4f}")

    joblib.dump(
        vectorizer,
        output / "tfidf.joblib",
        compress=3
    )

    print("Model saved to:", output)

if __name__ == "__main__":
    train()