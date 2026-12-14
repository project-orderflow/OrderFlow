from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

import joblib
import numpy as np

from core import run_core
from dataset import CATEGORIES


MODEL_PATH = Path(__file__).resolve().parent / "artifacts" / "v2" / "pipeline.joblib"


class MLcorePipeline:
    """One portable set of TF-IDF features, label order and native weights."""

    def __init__(self, vectorizer, weights):
        self.vectorizer = vectorizer
        self.weights = weights
        self.categories = tuple(CATEGORIES)
        self.version = "v2"

    def predict_with_scores(self, texts):
        X = self.vectorizer.transform(texts)
        valid = X.getnnz(axis=1) > 0
        labels = np.full(X.shape[0], "OTHER", dtype=object)
        scores = np.zeros(X.shape[0], dtype=np.float32)

        if valid.any():
            # The C++ bridge reads mlcore.txt from its working directory.
            with TemporaryDirectory() as tmp:
                (Path(tmp) / "mlcore.txt").write_bytes(self.weights)
                activations = run_core(X[valid], directory=tmp)
            labels[valid] = np.asarray(self.categories)[activations.argmax(axis=1)]
            scores[valid] = activations.max(axis=1)

        return labels, scores

    def predict(self, texts):
        return self.predict_with_scores(texts)[0]


@cache
def load_pipeline():
    model = joblib.load(MODEL_PATH)
    if model.categories != tuple(CATEGORIES):
        raise ValueError("Incompatible category order")
    return model
