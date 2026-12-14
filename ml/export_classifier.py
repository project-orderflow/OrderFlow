"""Repackage trusted local MLcore weights for use without training imports."""

from copy import copy
from pathlib import Path

import joblib

from core import MODEL_DIR
from dataset import CATEGORIES
from mlcore_pipeline import load_pipeline
from tokenizer import TOKEN_PATTERN, FORBIDDEN_WORDS


def export(path, version, vectorizer, weights):
    vectorizer = copy(vectorizer)
    # Store tokenizer data explicitly so the backend never imports ml/tokenizer.py.
    vectorizer.preprocessor = None
    artifact = dict(model_version=version, dataset_version="v1",
                    labels=tuple(CATEGORIES), vectorizer=vectorizer, weights=weights,
                    token_pattern=TOKEN_PATTERN.pattern, excluded=sorted(FORBIDDEN_WORDS))
    joblib.dump(artifact, path / f"{version}.joblib", compress=3)


def main():
    directory = Path(__file__).resolve().parent / "customer_request_classifier"
    export(directory, "v1", joblib.load(MODEL_DIR / "tfidf.joblib"),
           (MODEL_DIR / "mlcore.txt").read_bytes())
    model = load_pipeline()
    export(directory, model.version, model.vectorizer, model.weights)


if __name__ == "__main__":
    main()
