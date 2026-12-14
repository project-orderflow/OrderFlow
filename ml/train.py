from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import joblib
import numpy as np
from sklearn.metrics import accuracy_score, f1_score

from core import run_core
from dataset import CATEGORIES, load_dataset
from features import make_vectorizer
from mlcore_pipeline import MODEL_PATH, MLcorePipeline, load_pipeline
from split import SEED, split_dataset


def train(output=MODEL_PATH):
    train_set, validation, _ = split_dataset(load_dataset())
    vectorizer = make_vectorizer("char")
    X = vectorizer.fit_transform(train_set["text"])
    print("Train:", X.shape)
    print("Training MLcore...", flush=True)

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        start = perf_counter()
        run_core(X, labels=train_set["category"], directory=tmp,
                 hidden=0, epochs=50, seed=SEED)
        print(f"Training time: {perf_counter() - start:.1f} s")

        weights = (Path(tmp) / "mlcore.txt").read_bytes()
        model = MLcorePipeline(vectorizer, weights)
        candidate = Path(tmp) / "pipeline.joblib"
        joblib.dump(model, candidate, compress=3)

        texts = validation["text"]
        before = model.predict_with_scores(texts)
        after = joblib.load(candidate).predict_with_scores(texts)
        for expected, actual in zip(before, after):
            np.testing.assert_array_equal(expected, actual)

        predicted = after[0]
        truth = validation["category"]
        accuracy = accuracy_score(truth, predicted)
        macro_f1 = f1_score(truth, predicted, labels=CATEGORIES,
                            average="macro", zero_division=0)
        print(f"Validation accuracy: {accuracy:.2%}")
        print(f"Validation macro F1: {macro_f1:.4f}")
        candidate.replace(output)

    load_pipeline.cache_clear()
    print("Model saved to:", output)


if __name__ == "__main__":
    train()
