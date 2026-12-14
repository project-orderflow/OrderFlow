"""Sprint 4 comparison only. Does not publish or overwrite service artifacts."""

from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, precision_recall_fscore_support
from sklearn.svm import LinearSVC
from threadpoolctl import threadpool_limits

from challenge import CHALLENGE_PATH, validate_challenge
from core import run_core
from customer_request_classifier import Classifier
from dataset import CATEGORIES, load_dataset, validate_dataset
from features import make_vectorizer
from split import SEED, split_dataset
from tokenizer import normalize


HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "experiments"
ESTIMATORS = {"LogisticRegression": LogisticRegression, "LinearSVC": LinearSVC}


def metrics(truth, predicted):
    precision, recall, f1, _ = precision_recall_fscore_support(
        truth, predicted, labels=CATEGORIES, average="macro", zero_division=0
    )
    return dict(correct=int(np.sum(np.asarray(truth) == predicted)),
                accuracy=accuracy_score(truth, predicted),
                macro_precision=precision, macro_recall=recall, macro_f1=f1)


def load_splits():
    base = load_dataset()
    train, val, test = split_dataset(base)
    challenge = pd.read_csv(CHALLENGE_PATH)
    validate_challenge(challenge, base)
    extra = pd.read_csv(OUT / "hard_cases.csv")
    original = pd.concat([base, challenge.drop(columns="difficulty")])
    validate_dataset(pd.concat([original, extra], ignore_index=True))
    keys = extra.text.map(normalize)
    if (keys.eq("").any() or keys.duplicated().any()
            or keys.isin(original.text.map(normalize)).any()):
        raise ValueError("Empty or duplicate training supplement")
    if not extra.is_synthetic.all() or not extra.source.eq("generated").all():
        raise ValueError("Unexpected data source")
    return {"base": train, "extended": pd.concat([train, extra], ignore_index=True)}, val, test


def labels(model, X):
    predicted = np.asarray(model.predict(X), dtype=object)
    predicted[X.getnnz(axis=1) == 0] = "OTHER"
    return predicted


def search(name, train, val):
    rows = []
    winners = {}
    grid = product([(2, 4), (3, 5), (3, 6)], [1, 2], [3000, 6000])
    for ngrams, min_df, limit in grid:
        vec = make_vectorizer("char").set_params(
            ngram_range=ngrams, min_df=min_df, max_features=limit
        )
        X = vec.fit_transform(train.text)
        V = vec.transform(val.text)
        for family, weight in product(ESTIMATORS, [None, "balanced"]):
            model = ESTIMATORS[family](random_state=SEED, max_iter=5000, class_weight=weight)
            model.fit(X, train.category)
            result = metrics(val.category, labels(model, V))
            row = dict(model=family, training=name, ngrams=str(ngrams),
                       min_df=min_df, max_features=limit, class_weight=weight or "uniform",
                       **result)
            rows.append(row)
            if family not in winners or row["macro_f1"] > winners[family][0]["macro_f1"]:
                winners[family] = (row, vec, model)
    return rows, winners


def native_trial(train, val, test):
    vec = make_vectorizer("char")
    X = vec.fit_transform(train.text)
    with TemporaryDirectory() as tmp:
        run_core(X, train.category, hidden=0, epochs=50, seed=SEED, directory=tmp)
        for split, data in [("validation", val), ("manual_test", test)]:
            V = vec.transform(data.text)
            scores = run_core(V, directory=tmp)
            pred = np.asarray(CATEGORIES)[scores.argmax(axis=1)]
            pred[V.getnnz(axis=1) == 0] = "OTHER"
            yield dict(model="MLcore", training="extended", split=split,
                       **metrics(data.category, pred))


def main():
    variants, val, test = load_splits()
    grid, finalists, report = [], [], []
    with threadpool_limits(limits=1):
        for name, train in variants.items():
            rows, winners = search(name, train, val)
            grid.extend(rows)
            finalists.extend(winners.values())

    # Fix all four choices on validation before scoring any held-out texts.
    for row, vectorizer, model in finalists:
        for split, data in [("validation", val), ("manual_test", test)]:
            pred = labels(model, vectorizer.transform(data.text))
            report.append(dict(model=row["model"], training=row["training"],
                               split=split, **metrics(data.category, pred)))
    for version in ("v1", "v2"):
        with Classifier(version) as model:
            for split, data in [("validation", val), ("manual_test", test)]:
                replies = [r for i in range(0, len(data), 100)
                           for r in model.predict_batch(data.text.iloc[i:i + 100].tolist())]
                pred = np.asarray([r["label"] for r in replies])
                report.append(dict(model="MLcore-" + version, training="base",
                                   split=split, **metrics(data.category, pred)))
    report.extend(native_trial(variants["extended"], val, test))
    results = pd.DataFrame(report)
    pd.DataFrame(grid).to_csv(OUT / "validation_grid.csv", index=False, float_format="%.8f")
    results.to_csv(OUT / "comparison.csv", index=False, float_format="%.8f")
    print(pd.DataFrame([row for row, _, _ in finalists]).to_string(index=False))
    print(results.to_string(index=False))


if __name__ == "__main__":
    main()
