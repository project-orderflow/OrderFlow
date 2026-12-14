from mlcore_pipeline import load_pipeline
from priority import get_priority


def predict(text):
    labels, scores = load_pipeline().predict_with_scores([text])
    return str(labels[0]), float(scores[0])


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
