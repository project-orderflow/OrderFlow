from pathlib import Path
import subprocess

import numpy as np

from dataset import CATEGORIES


ROOT = Path(__file__).resolve().parent

EXE = ROOT.parent / "cmake-build-release" / "OrderFlow.exe"

MODEL_DIR = ROOT / "artifacts" / "v1"

def run_core(
    X,
    labels=None,
    *,
    directory=MODEL_DIR,
    hidden=32,
    epochs=50,
    seed=42
):
    if not EXE.is_file():
        raise FileNotFoundError(
            f"Build OrderFlow in Release first: {EXE}"
        )

    X = X.tocsr(copy=True)
    X.sum_duplicates()

    n, width = X.shape

    if n == 0 or width == 0:
        raise ValueError("Empty feature matrix")

    training = labels is not None

    lines = [f"{n} {width}"]

    if training:
        labels = list(labels)

        if len(labels) != n:
            raise ValueError(
                "Expected one label per row"
            )

        lines.append(
            f"{hidden} {epochs} {seed}"
        )

    for i in range(n):
        start, end = X.indptr[i:i + 2]

        row = []

        if training:
            row.append(
                str(CATEGORIES.index(labels[i]))
            )

        row.append(str(end - start))

        for j in range(start, end):
            row.append(str(X.indices[j]))
            row.append(f"{X.data[j]:.9g}")

        lines.append(" ".join(row))

    #запуск MLcore

    directory = Path(directory)

    if training:
        directory.mkdir(
            parents=True,
            exist_ok=True
        )

    mode = "train" if training else "predict"

    process = subprocess.run(
        [str(EXE), mode],
        input="\n".join(lines) + "\n",
        cwd=directory,
        text=True,
        capture_output=True,
        timeout=600,
    )
    if process.returncode != 0:
        raise RuntimeError(
            process.stderr.strip() or "MLcore failed"
        )

    if training:
        return

    scores = np.loadtxt(
        process.stdout.splitlines(),
        dtype=np.float32,
        ndmin=2
    )

    if (
            scores.shape != (n, len(CATEGORIES))
            or not np.isfinite(scores).all()
    ):
        raise ValueError("Invalid MLcore scores")

    return scores

if __name__ == "__main__":
    from tempfile import TemporaryDirectory
    from scipy.sparse import csr_matrix

    samples = csr_matrix(
        np.tile(
            np.eye(6, dtype=np.float32),
            (20, 1)
        )
    )

    with TemporaryDirectory() as tmp:
        run_core(
            samples,
            CATEGORIES * 20,
            directory=tmp
        )

        scores = run_core(
            samples[:6],
            directory=tmp
        )

        print("Scores:", scores.shape)
        print("Predictions:", scores.argmax(axis=1))