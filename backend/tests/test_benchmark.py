import pytest
from benchmark import Budget, Outcome, OverBudgetError, error_rates, normalise, summarise


def _outcome(reference, transcript, latency=1.0, ok=True):
    return Outcome("rest", "hi-IN", "x", 10, ok, latency, reference, transcript)


def test_normalising_drops_punctuation_but_keeps_vowel_signs():
    assert normalise("कल, सुबह की गाड़ी।") == normalise("कल सुबह की गाड़ी")
    assert normalise("कि") != normalise("की")


def test_error_rates():
    rates = error_rates([_outcome("एक दो तीन चार", "एक दो तीन पाँच")])
    assert rates["wer"] == 0.25
    assert error_rates([_outcome("एक", None, ok=False)]) == {"clips": 0}


def test_summary_counts_failures_and_leaves_them_out_of_latency():
    good = [_outcome("एक", "एक", latency=n) for n in (1, 2, 3)]
    summary = summarise([*good, _outcome("एक", None, latency=99, ok=False)])["rest"]
    assert (summary["calls"], summary["errors"], summary["error_rate"]) == (4, 1, 0.25)
    assert summary["latency_p50_seconds"] == 2


def test_budget_is_remembered_between_runs(tmp_path):
    ledger = tmp_path / "ledger.json"
    Budget(1, ledger).take(40)
    with pytest.raises(OverBudgetError):
        Budget(1, ledger).take(21)
