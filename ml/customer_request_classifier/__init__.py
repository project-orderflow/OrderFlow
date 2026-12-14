"""CPU inference for the OrderFlow customer request classifier."""

import re
from functools import cache
from pathlib import Path

import joblib
import numpy as np

from .session import NativeSession


MAX_LENGTH = 4000
MAX_BATCH = 128
MODEL_VERSION = "v2"
DATASET_VERSION = "v1"
LABELS = ("PAYMENT", "DELIVERY", "RETURN", "PRODUCT", "ACCOUNT", "OTHER")


def validate_text(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Expected a non-empty string")
    if len(text) > MAX_LENGTH:
        raise ValueError(f"Maximum input length is {MAX_LENGTH} characters")
    text.encode("utf-8")
    return text


def _encode(X):
    X = X.tocsr(copy=True)
    X.sum_duplicates()
    n, width = X.shape
    lines = [f"{n} {width}"]
    for i in range(n):
        start, end = X.indptr[i:i + 2]
        pairs = (f"{X.indices[j]} {X.data[j]:.9g}" for j in range(start, end))
        lines.append(" ".join([str(end - start), *pairs]))
    return ("\n".join(lines) + "\n").encode("ascii")


class Classifier:
    def __init__(self, version=MODEL_VERSION):
        if version not in ("v1", "v2"):
            raise ValueError("Unknown model version")
        path = Path(__file__).with_name(version + ".joblib")
        artifact = joblib.load(path)
        if (artifact["model_version"] != version
                or artifact["dataset_version"] != DATASET_VERSION
                or tuple(artifact["labels"]) != LABELS):
            raise ValueError("Incompatible classifier artifact")
        self.version = version
        self.vectorizer = artifact["vectorizer"]
        self.pattern = re.compile(artifact["token_pattern"])
        self.excluded = set(artifact["excluded"])
        self.session = NativeSession(artifact["weights"])

    def _normalize(self, text):
        tokens = self.pattern.findall(text.lower().replace("ё", "е"))
        return " ".join(token for token in tokens if token not in self.excluded)

    def predict_batch(self, texts):
        if not isinstance(texts, (list, tuple)) or not 1 <= len(texts) <= MAX_BATCH:
            raise ValueError(f"Expected 1 to {MAX_BATCH} texts")
        X = self.vectorizer.transform([self._normalize(validate_text(s)) for s in texts])
        response = self.session.exchange(_encode(X), len(texts))
        scores = np.asarray(response, dtype=np.float32)
        if (scores.shape != (len(texts), len(LABELS))
                or not np.isfinite(scores).all() or (scores < 0).any() or (scores > 1).any()):
            raise RuntimeError("Invalid MLcore scores")
        results = []
        for count, row in zip(X.getnnz(axis=1), scores):
            label, score = "OTHER", 0.0
            if count:
                index = row.argmax()
                label, score = LABELS[index], float(row[index])
            results.append({"label": label, "score": score, "model_version": self.version})
        return results

    def predict(self, text):
        return self.predict_batch([text])[0]

    def close(self):
        self.session.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@cache
def load_model(version=MODEL_VERSION):
    return Classifier(version)


def predict(text):
    return load_model().predict(text)


def predict_batch(texts):
    return load_model().predict_batch(texts)
