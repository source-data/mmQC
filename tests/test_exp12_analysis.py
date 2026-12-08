"""exp-12's decision rule, as preregistered (thinking/experiments/exp-12-providers.md § The comparison)."""

from __future__ import annotations

import importlib.util
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_PATH = Path(__file__).resolve().parents[1] / "experiments" / "exp-12-providers" / "analysis.py"
_spec = importlib.util.spec_from_file_location("exp12_analysis", _PATH)
analysis = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(analysis)

E1, E2 = analysis.DECIDING
UNDECIDED = (-0.05, 0.05)
EQUIVALENT = (-0.01, 0.01)
A_BETTER = (0.03, 0.08)          # a - b excludes 0, in a's favour


def intervals(models, default=UNDECIDED, **_):
    """Every pair undecided on both endpoints unless overridden."""
    return {(a, b, e): default for a, b in combinations(models, 2) for e in (E1, E2)}


@pytest.mark.parametrize("low, high, verdict", [
    (0.03, 0.08, "better"), (-0.08, -0.03, "better"),
    (-0.01, 0.015, "equivalent"), (0.005, 0.015, "both"),
    (-0.05, 0.05, "undecided"), (-0.01, 0.03, "undecided"),
])
def test_classify(low, high, verdict):
    assert analysis.classify(low, high) == verdict


def test_an_interval_stored_one_way_is_read_the_other():
    iv = {("a", "b", E1): (0.01, 0.04)}
    assert analysis.interval(iv, "b", "a", E1) == (-0.04, -0.01)
    assert analysis.is_better(iv, "a", "b", E1) and not analysis.is_better(iv, "b", "a", E1)


def test_a_model_better_than_each_other_on_one_endpoint_is_best():
    models = ["a", "b", "c"]
    iv = intervals(models, default=EQUIVALENT)
    iv[("a", "b", E1)] = A_BETTER
    iv[("a", "c", E2)] = A_BETTER
    result = analysis.outcome(models, iv)
    assert result["best"] == "a" and result["outcome"] == analysis.OUTCOME_BEST
    assert result["top_set"] == ["a"] and result["hypothesis"] == "supported"
    assert not analysis.should_extend(models, iv)


def test_better_on_one_endpoint_and_worse_on_the_other_is_not_best():
    models = ["a", "b"]
    iv = intervals(models)
    iv[("a", "b", E1)] = A_BETTER
    iv[("a", "b", E2)] = (-0.08, -0.03)
    assert analysis.best_model(models, iv) is None
    assert analysis.top_set(models, iv) == [], "each is beaten by the other on one endpoint"


def test_undecided_against_one_rival_is_not_best_and_extends():
    models = ["a", "b", "c"]
    iv = intervals(models)
    iv[("a", "c", E1)] = A_BETTER
    iv[("b", "c", E1)] = A_BETTER          # a, b undecided; both beat c
    result = analysis.outcome(models, iv)
    assert result["best"] is None and result["top_set"] == ["a", "b"]
    assert result["outcome"] == analysis.OUTCOME_UNDECIDED
    assert result["hypothesis"] == "inconclusive"
    assert analysis.should_extend(models, iv)


def test_a_top_set_equivalent_on_both_endpoints_stops_at_three():
    models = ["a", "b", "c"]
    iv = intervals(models)
    iv[("a", "b", E1)] = iv[("a", "b", E2)] = EQUIVALENT
    iv[("a", "c", E1)] = iv[("b", "c", E2)] = A_BETTER
    result = analysis.outcome(models, iv)
    assert result["top_set"] == ["a", "b"] and result["outcome"] == analysis.OUTCOME_EQUIVALENT
    assert result["hypothesis"] == "not supported"
    assert not analysis.should_extend(models, iv)


def test_a_single_model_top_set_that_is_not_best_is_undecided_and_extends():
    # a is undecided against b; b is beaten by c; c is beaten by a.
    models = ["a", "b", "c"]
    iv = intervals(models)
    iv[("c", "b", E1)] = A_BETTER
    iv[("a", "c", E1)] = A_BETTER
    result = analysis.outcome(models, iv)
    assert result["best"] is None and result["top_set"] == ["a"]
    assert result["outcome"] == analysis.OUTCOME_UNDECIDED and result["note"]
    assert set(result["undecided_pairs"]) == {("a", "b", E1), ("a", "b", E2)}
    assert analysis.should_extend(models, iv)


def test_a_single_model_top_set_equivalent_to_its_only_rival_stays_equivalent():
    # a ties b within the margin; b is beaten by c; c is beaten by a.
    models = ["a", "b", "c"]
    iv = intervals(models)
    iv[("a", "b", E1)] = iv[("a", "b", E2)] = EQUIVALENT
    iv[("c", "b", E1)] = A_BETTER
    iv[("a", "c", E1)] = A_BETTER
    result = analysis.outcome(models, iv)
    assert result["top_set"] == ["a"] and result["outcome"] == analysis.OUTCOME_EQUIVALENT
    assert result["note"]
    assert not analysis.should_extend(models, iv)


def test_a_cycle_leaves_no_top_set_and_is_undecided_and_extends():
    models = ["a", "b", "c"]
    iv = intervals(models)
    iv[("a", "b", E1)] = A_BETTER
    iv[("b", "c", E1)] = A_BETTER
    iv[("c", "a", E1)] = A_BETTER
    result = analysis.outcome(models, iv)
    assert result["top_set"] == [] and result["outcome"] == analysis.OUTCOME_UNDECIDED
    assert result["note"]
    assert analysis.should_extend(models, iv)


def test_a_missing_arm_is_an_error_not_a_smaller_comparison():
    models = ["a", "b", "c"]
    iv = intervals(["a", "b"])
    with pytest.raises(KeyError, match="c"):
        analysis.outcome(models, iv)


def test_pairwise_intervals_pair_figures_and_name_the_better_model():
    rows = []
    for example in ("f1", "f2", "f3"):
        rows += [{"condition": "a", "endpoint": E1, "example": example, "rate": 0.9},
                 {"condition": "b", "endpoint": E1, "example": example, "rate": 0.8}]
    iv, table = analysis.pairwise_intervals(pd.DataFrame(rows), ["a", "b"], [E1],
                                            np.random.default_rng(0))
    low, high = iv[("a", "b", E1)]
    assert low == pytest.approx(0.1) and high == pytest.approx(0.1)
    assert table.loc[0, "verdict"] == "better: a" and table.loc[0, "n_figures"] == 3
