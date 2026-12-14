from functools import cache

import joblib

from priority import get_priority
from core import MODEL_DIR, run_core
from dataset import CATEGORIES

@cache
def load_vectorizer():
    return joblib.load(
        MODEL_DIR / "tfidf.joblib"
    )

def decode(scores):
    index = scores.argmax()
    return CATEGORIES[index], float(scores[index])

def predict(text):
    X = load_vectorizer().transform([text])

    if X.nnz == 0:
        return "OTHER", 0.0

    return decode(run_core(X)[0])

def main():
    print("MLcore ready. Type /exit to quit.")

    while True:
        try:
            text = input("Request: ").strip()

        except (EOFError, KeyboardInterrupt):
            break

        if text == "/exit":
            break

        if not text:
            continue

        category, score = predict(text)

        priority = get_priority(text)

        print(
            f"Category: {category} | "
            f"Priority: {priority} | "
            f"Score: {score:.4f}"
        )


if __name__ == "__main__":
    main()