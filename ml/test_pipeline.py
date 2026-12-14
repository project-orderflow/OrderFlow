import unittest

import numpy as np

from dataset import CATEGORIES, load_dataset
from mlcore_pipeline import load_pipeline
from predict import predict
from split import split_dataset


class PipelineTest(unittest.TestCase):
    def test_empty_features(self):
        self.assertEqual(predict("!!!"), ("OTHER", 0.0))

    def test_inference_matches_batch(self):
        _, _, test = split_dataset(load_dataset())
        self.assertEqual(len(test), 60)
        model = load_pipeline()
        labels, scores = model.predict_with_scores(test["text"])
        self.assertEqual(len(labels), len(test))
        self.assertTrue(np.isfinite(scores).all())
        for text, label, score in zip(test["text"], labels, scores):
            self.assertIn(label, CATEGORIES)
            self.assertEqual(predict(text), (label, float(score)))


if __name__ == "__main__":
    unittest.main()
