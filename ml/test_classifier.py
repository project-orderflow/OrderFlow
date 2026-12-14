import json
import subprocess
import sys
import unittest
from pathlib import Path

from customer_request_classifier import Classifier


class ClassifierTests(unittest.TestCase):
    def test_versions(self):
        path = Path(__file__).parent / "customer_request_classifier" / "smoke.json"
        examples = json.loads(path.read_text(encoding="utf-8"))
        texts = [example["text"] for example in examples]
        for version in ("v1", "v2"):
            with self.subTest(version=version), Classifier(version) as model:
                batch = model.predict_batch(texts)
                self.assertEqual([item["label"] for item in batch],
                                 [example["label"] for example in examples])
                self.assertEqual(batch, [model.predict(text) for text in texts])
                for item in batch:
                    self.assertEqual(set(item), {"label", "score", "model_version"})
                    self.assertEqual(item["model_version"], version)
                    self.assertTrue(0 <= item["score"] <= 1)
            self.assertFalse(model.session.ready)

    def test_boundaries(self):
        with Classifier() as model:
            for text in ("", " \t\n", None, 123, "я" * 4001, "\ud800"):
                with self.assertRaises(ValueError):
                    model.predict(text)
            for batch in ([], "test", ["test", " "], ["test"] * 129):
                with self.assertRaises(ValueError):
                    model.predict_batch(batch)
            self.assertEqual(model.predict("🚀" * 4000), {
                "label": "OTHER", "score": 0.0, "model_version": "v2"
            })
            self.assertEqual(len(model.predict_batch(["тест"] * 128)), 128)

    def test_cached_predict_shutdown(self):
        # A failed atexit callback can write to stderr even with exit code zero.
        program = (
            "from customer_request_classifier import predict, predict_batch\n"
            "assert predict('!!!')['label'] == 'OTHER'\n"
            "assert len(predict_batch(['test', '!!!'])) == 2\n"
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", program],
            cwd=Path(__file__).parent, capture_output=True, timeout=30
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)
        self.assertNotIn(b"PermissionError", result.stderr)

    def test_restart(self):
        with Classifier() as model:
            first = model.predict("Как оформить возврат?")
            proc = model.session.process
            proc.stdin.close()
            proc.wait(timeout=5)
            self.assertEqual(model.predict("Как оформить возврат?"), first)
            self.assertIsNot(model.session.process, proc)


if __name__ == "__main__":
    unittest.main()
