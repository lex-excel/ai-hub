"""Test scoring without running any model."""
import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("model_eval", Path(__file__).resolve().parents[1] / "scripts/model-eval.py")
model_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model_eval)


class ModelEvalTests(unittest.TestCase):
    def test_same_checks_count_retries_and_unknown_prices(self):
        row = {"model": "mock", "case": "weighted_cost", "answer": {"total_units": 5, "weighted_unit_cost": 16},
               "attempts": 2, "cost": None}
        data = model_eval.score([row])["mock"]
        self.assertEqual((data["passed_cases"], data["known_cost_cases"], data["retries_in_known_cases"]), (1, 0, 1))
        self.assertFalse(data["comparable"])

    def test_does_not_treat_zero_as_false_and_checks_currency(self):
        row = {"model": "mock", "case": "blocked_route", "answer": {"action": "clarify", "paid_fallback": 0, "modify_files": False}}
        self.assertEqual(model_eval.score([row])["mock"]["passed_cases"], 0)
        with self.assertRaises(ValueError):
            model_eval.score([{**row, "cost": 0.25}])
        with self.assertRaises(ValueError):
            model_eval.score([row, row])
