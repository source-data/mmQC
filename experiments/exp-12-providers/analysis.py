"""exp-12's decision rule: pairs classified, the best model, the top set.

Pure functions over bootstrap intervals, so that the rule preregistered in
thinking/experiments/exp-12-providers.md § The comparison is tested before
any number exists. The notebook computes per-figure endpoints; this module
pairs them, bootstraps them and reads the rule.

An interval is that of ``a - b`` over figures (replicates averaged first),
keyed ``(a, b, endpoint)``; either order may be stored.
"""

from __future__ import annotations

from itertools import combinations
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

MARGIN = 0.02
#: E1 and E2 decide; E3 is reported. The labels exp-11's notebook writes.
DECIDING = ("E1 layer S", "E2 layer 1")
SEED = 20261204
RESAMPLES = 10_000

OUTCOME_BEST = "one best model"
OUTCOME_EQUIVALENT = "top set, equivalent"
OUTCOME_UNDECIDED = "top set, undecided"
_HYPOTHESIS = {OUTCOME_BEST: "supported", OUTCOME_EQUIVALENT: "not supported",
               OUTCOME_UNDECIDED: "inconclusive"}

Interval = Tuple[float, float]
Intervals = Mapping[Tuple[str, str, str], Interval]


def bootstrap_interval(diff: Sequence[float], rng: np.random.Generator,
                       resamples: int = RESAMPLES) -> Interval:
    values = np.asarray(diff, dtype=float)
    values = values[~np.isnan(values)]
    if values.size == 0:
        raise ValueError("no paired figures to bootstrap")
    means = rng.choice(values, size=(resamples, values.size), replace=True).mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return float(low), float(high)


def classify(low: float, high: float, margin: float = MARGIN) -> str:
    """exp-07's classes; "both" excludes 0 *and* lies within the margin."""
    differs = low > 0 or high < 0
    within = low >= -margin and high <= margin
    return {(True, True): "both", (True, False): "better",
            (False, True): "equivalent", (False, False): "undecided"}[(differs, within)]


def interval(intervals: Intervals, m: str, n: str, endpoint: str) -> Interval:
    if (m, n, endpoint) in intervals:
        return intervals[(m, n, endpoint)]
    if (n, m, endpoint) in intervals:
        low, high = intervals[(n, m, endpoint)]
        return -high, -low
    raise KeyError(f"no interval for {m} - {n} on {endpoint}")


def is_better(intervals: Intervals, m: str, n: str, endpoint: str) -> bool:
    return interval(intervals, m, n, endpoint)[0] > 0


def is_equivalent(intervals: Intervals, m: str, n: str, endpoint: str,
                  margin: float = MARGIN) -> bool:
    low, high = interval(intervals, m, n, endpoint)
    return low >= -margin and high <= margin


def pairwise_intervals(per_figure: pd.DataFrame, models: Sequence[str],
                       endpoints: Sequence[str], rng: np.random.Generator,
                       resamples: int = RESAMPLES) -> Tuple[Dict, pd.DataFrame]:
    """Every pair's paired difference per endpoint, its interval and class."""
    found: Dict[Tuple[str, str, str], Interval] = {}
    rows: List[Dict[str, Any]] = []
    for endpoint in endpoints:
        sub = per_figure[per_figure["endpoint"] == endpoint].pivot_table(
            index="example", columns="condition", values="rate")
        for a, b in combinations(models, 2):
            if a not in sub or b not in sub:
                continue
            diff = (sub[a] - sub[b]).dropna().to_numpy()
            if not len(diff):
                continue
            low, high = bootstrap_interval(diff, rng, resamples)
            found[(a, b, endpoint)] = (low, high)
            verdict = classify(low, high)
            if verdict in ("better", "both"):
                verdict += f": {a if low > 0 else b}"
            rows.append({"a": a, "b": b, "pair": f"{a} - {b}", "endpoint": endpoint,
                         "difference": float(diff.mean()), "ci_low": low, "ci_high": high,
                         "n_figures": int(len(diff)), "verdict": verdict})
    return found, pd.DataFrame(rows)


def _beaten(models, intervals, m, deciding) -> bool:
    return any(is_better(intervals, n, m, e) for n in models if n != m for e in deciding)


def best_model(models: Sequence[str], intervals: Intervals,
               deciding: Sequence[str] = DECIDING) -> Optional[str]:
    """M is best if, against each other N, M - N is better on at least one
    deciding endpoint and N - M is better on none."""
    winners = [
        m for m in models
        if all(any(is_better(intervals, m, n, e) for e in deciding)
               and not any(is_better(intervals, n, m, e) for e in deciding)
               for n in models if n != m)
    ]
    assert len(winners) <= 1, f"the rule admits at most one best model, got {winners}"
    return winners[0] if winners else None


def top_set(models: Sequence[str], intervals: Intervals,
            deciding: Sequence[str] = DECIDING) -> List[str]:
    """The models no other model is better than on any deciding endpoint."""
    return [m for m in models if not _beaten(models, intervals, m, deciding)]


def outcome(models: Sequence[str], intervals: Intervals,
            deciding: Sequence[str] = DECIDING, margin: float = MARGIN) -> Dict[str, Any]:
    best = best_model(models, intervals, deciding)
    top = top_set(models, intervals, deciding)
    undecided = [(a, b, e) for a, b in combinations(top, 2) for e in deciding
                 if not is_equivalent(intervals, a, b, e, margin)]
    note = ""
    if len(top) == 1 and best is None:
        # Deviation of 2026-12-08 (pre-run): what keeps the lone model from best is
        # its undecided pairs against the rivals it does not beat.
        m = top[0]
        undecided = [(m, n, e) for n in models if n != m
                     if not any(is_better(intervals, m, n, e2) for e2 in deciding)
                     for e in deciding if not is_equivalent(intervals, m, n, e, margin)]
    if best is not None:
        name = OUTCOME_BEST
    elif not top:
        name = OUTCOME_UNDECIDED
        note = ("empty top set: every model is beaten by another on E1 or E2 "
                "(a cycle); reported as undecided, extension proposed (deviation 2026-12-08)")
    elif not undecided:
        name = OUTCOME_EQUIVALENT
        if len(top) == 1:
            note = (f"single-model top set ({top[0]}) that is not best: equivalent within "
                    "the margin to every rival it does not beat")
    else:
        name = OUTCOME_UNDECIDED
        if len(top) == 1:
            note = (f"single-model top set ({top[0]}) that is not best: undecided against "
                    "a rival; reported as undecided, extension proposed (deviation 2026-12-08)")
    return {"outcome": name, "hypothesis": _HYPOTHESIS[name], "best": best,
            "top_set": top, "undecided_pairs": undecided, "note": note}


def should_extend(models: Sequence[str], intervals: Intervals,
                  deciding: Sequence[str] = DECIDING, margin: float = MARGIN) -> bool:
    """Extend whenever the outcome is `top set, undecided`: the spec's case (a
    top set of several models with a pair undecided on E1 or E2) and, by the
    deviation of 2026-12-08, an empty top set or a lone top model undecided
    against a rival. The author decides."""
    return outcome(models, intervals, deciding, margin)["outcome"] == OUTCOME_UNDECIDED
