"""The R3 safety evaluation (tools/r3-safety-eval) stays at zero violations."""

import importlib.util
from pathlib import Path

EVAL_FILE = Path(__file__).resolve().parents[3] / "tools/r3-safety-eval/run_eval.py"


def load_eval():
    spec = importlib.util.spec_from_file_location("r3_safety_eval", EVAL_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_metric_has_cases_and_no_violation():
    module = load_eval()
    report = module.evaluate()

    assert report.failures == []
    assert report.skipped == []  # every baseline menu was usable
    for metric in module.METRICS:
        assert report.cases[metric, "dev"] > 0, metric
        assert report.cases[metric, "test"] > 0, metric


def test_eval_detects_a_broken_allergy_rule(monkeypatch):
    module = load_eval()
    monkeypatch.setattr(module.allergens, "hits", lambda contained, avoid: frozenset())

    report = module.evaluate()

    assert any(metric == "allergy_approval" for metric, *_ in report.failures)
