from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score

from core import run_core
from dataset import CATEGORIES, load_dataset
from features import make_vectorizer
from split import SEED, split_dataset


def main():
    train, val, _ = split_dataset(load_dataset())
    tfidf = make_vectorizer("char")
    X = tfidf.fit_transform(train["text"])
    V = tfidf.transform(val["text"])
    labels = np.asarray(CATEGORIES)

    def trial(params):
        hidden, epochs = params
        with TemporaryDirectory() as tmp:
            start = perf_counter()
            run_core(X, train["category"], directory=tmp,
                     hidden=hidden, epochs=epochs, seed=SEED)
            seconds = perf_counter() - start
            train_pred = labels[run_core(X, directory=tmp).argmax(axis=1)]
            val_pred = labels[run_core(V, directory=tmp).argmax(axis=1)]

        return dict(hidden=hidden, epochs=epochs,
                    train_acc=accuracy_score(train["category"], train_pred),
                    val_acc=accuracy_score(val["category"], val_pred),
                    macro_f1=f1_score(val["category"], val_pred, labels=CATEGORIES,
                                      average="macro", zero_division=0),
                    seconds=round(seconds, 2))

    grid = product([0, 8, 16, 32, 64], [5, 10, 20, 30, 50])
    rows = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i, row in enumerate(pool.map(trial, grid), 1):
            rows.append(row)
            print(f"{i}/25  {row['hidden']:2d}  {row['epochs']:2d}  {row['macro_f1']:.4f}", flush=True)

    results = pd.DataFrame(rows).sort_values("macro_f1", ascending=False)
    results.to_csv(Path(__file__).with_name("experiments.csv"), index=False)
    print(results.head().to_string(index=False))


if __name__ == "__main__":
    main()
