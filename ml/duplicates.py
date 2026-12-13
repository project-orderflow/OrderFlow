from difflib import SequenceMatcher
from itertools import combinations

import pandas as pd

from dataset import load_dataset
from tokenizer import tokenize


def comparison_key(text: str) -> str:
    return " ".join(tokenize(text))


def find_candidates(
    data: pd.DataFrame,
    threshold: float = 0.70
) -> pd.DataFrame:

    if not 0 < threshold <= 1:
        raise ValueError("Threshold must be in (0, 1]")

    rows = data.sort_values("id").copy()
    rows["key"] = rows["text"].map(comparison_key)

    pairs = []

    for a, b in combinations(rows.itertuples(index=False), 2):

        if a.text == b.text:
            kind, score = "exact", 1.0

        elif not a.key or not b.key:
            continue

        elif a.key == b.key:
            kind, score = "normalized", 1.0

        else:
            matcher = SequenceMatcher(
                None, a.key, b.key, autojunk=False
            )

            if matcher.quick_ratio() < threshold:
                continue

            reverse = SequenceMatcher(
                None, b.key, a.key, autojunk=False
            )

            score = max(
                matcher.ratio(),
                reverse.ratio()
            )

            if score < threshold:
                continue

            kind = "near"

        pairs.append(
            (a.id, b.id, kind, score, a.text, b.text)
        )

    columns = [
        "id_a",
        "id_b",
        "kind",
        "score",
        "text_a",
        "text_b"
    ]

    report = pd.DataFrame(pairs, columns=columns)

    return report.sort_values(
        "score",
        ascending=False,
        kind="stable"
    )


if __name__ == "__main__":
    report = find_candidates(load_dataset())

    print(f"Pairs to review: {len(report)}")
    print(report.round(4).to_string(index=False))