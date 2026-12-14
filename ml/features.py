import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from tokenizer import normalize

def make_vectorizer(mode: str = "char") -> TfidfVectorizer:

    common = dict(
        preprocessor=normalize,
        lowercase=False,
        min_df=2,
        norm="l2",
        dtype=np.float32,

    )

    if mode == "word":
        return TfidfVectorizer(
            **common,
            tokenizer=str.split,
            token_pattern=None,
            ngram_range=(1, 2),
        )
    if mode == "char":
        return TfidfVectorizer(
            **common,
            analyzer="char_wb",
            ngram_range=(3, 5),
            max_features=6000,
        )

    raise ValueError(f"Unknown feature mode: {mode}")

if __name__ == "__main__":
    from dataset import load_dataset
    from split import split_dataset

    train, validation, _ = split_dataset(load_dataset())

    for method in ("word", "char"):
        vectorizer = make_vectorizer(method)

        X_train = vectorizer.fit_transform(train["text"])
        X_val = vectorizer.transform(validation["text"])

        print(
            method,
            "Train:", X_train.shape,
            "Validation:", X_val.shape
        )

        print(
            "Empty rows:",
            (X_train.getnnz(axis=1) == 0).sum(),
            (X_val.getnnz(axis=1) == 0).sum()
        )

        sample = vectorizer.transform(
            ["Не могу оплатить заказ!"]
        )

        print("Nonzero features:", sample.nnz)

        names = vectorizer.get_feature_names_out()

        for index in sample.indices[:6]:
            print(
                index,
                repr(str(names[index])),
                round(float(sample[0, index]), 4)
            )