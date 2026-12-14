"""Warm CPU latency of the Python interface, including TF-IDF and native IPC."""

import json
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from customer_request_classifier import Classifier


def measure(call, repeats=50):
    call()
    times = []
    for _ in range(repeats):
        start = perf_counter_ns()
        call()
        times.append((perf_counter_ns() - start) / 1e6)
    return median(times), sorted(times)[ceil(0.95 * repeats) - 1]


def main():
    directory = Path(__file__).parent / "customer_request_classifier"
    examples = json.loads((directory / "smoke.json").read_text(encoding="utf-8"))
    texts = [row["text"] for row in examples if row["label"] != "OTHER"]
    batch = (texts * 32)[:32]
    for version in ("v1", "v2"):
        with Classifier(version) as model:
            single = measure(lambda: model.predict(texts[0]))
            many = measure(lambda: model.predict_batch(batch))
            print(f"{version} single median/p95 ms: {single[0]:.3f}/{single[1]:.3f}")
            print(f"{version} batch 32 median/p95 ms: {many[0]:.3f}/{many[1]:.3f}")


if __name__ == "__main__":
    main()
