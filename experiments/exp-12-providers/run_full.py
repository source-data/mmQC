"""exp-12-full: `run.py`'s eighteen arms (six models x low/medium/high), with
every output -- arms, smoke, manifest -- under ``experiments/runs/exp-12-full/``,
apart from the medium-only run under ``experiments/runs/exp-12-providers/``.

Same code, guards and arguments as `run.py`, which is left untouched so the
medium-only run's code guard still holds. Usage:

    uv run python experiments/exp-12-providers/run_full.py --dry-run
    uv run python experiments/exp-12-providers/run_full.py
    uv run python experiments/exp-12-providers/run_full.py --extend   # only on the author's go-ahead
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ALIAS = "exp-12-full"

_spec = importlib.util.spec_from_file_location("exp12_run", Path(__file__).with_name("run.py"))
exp12 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(exp12)
# main() reads the module global for every root it writes or guards.
exp12.RUNS = exp12.REPO / "experiments" / "runs" / ALIAS


if __name__ == "__main__":
    raise SystemExit(exp12.main())
