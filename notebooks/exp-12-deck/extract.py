"""Extract the exp-12 @medium results the deck needs.

Runs notebooks/experiments/exp-12-providers-medium.ipynb on a temporary copy beside it (the
notebook resolves paths from its own folder) with one extra cell at the end that dumps
data/data.json (chart data), data/e2_session.csv and data/usage_session.csv. The tracked
notebook is not changed. Run from the repo root:  uv run notebooks/exp-12-deck/extract.py
"""
import json, os, subprocess, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NB_DIR = HERE.parent / "experiments"
NB = NB_DIR / "exp-12-providers-medium.ipynb"
OUT = HERE / "data"

DUMP = r'''
import json as _json
_out = Path(os.environ["DECK_DATA"])
_short = lambda x: (x.replace("@medium", "").replace("claude-", "").replace("gpt-6.1-", "")
                    .replace("gpt-6-", "").replace("-5-5", ""))
def _pivot(frame, cols="condition", index="check"):
    f = frame[frame["condition"].isin(ARMS)].copy(); f["condition"] = f["condition"].map(_short)
    return f.pivot_table(index=index, columns=cols, values="mean").round(3).to_dict()
_cost = pd.DataFrame(rows)  # cost/time table of the "Cost and time per figure" cell
_cost = _cost[_cost["condition"].isin(ARMS)].assign(condition=lambda f: f["condition"].map(_short))
_data = {
    "e": {e: {_short(c): list(bootstrap_mean(endpoints[(endpoints.condition == c) & (endpoints.endpoint == e)]["rate"],
                                             np.random.default_rng(SEED))[:3]) for c in ARMS}
          for e in ("E1 layer S", "E2 layer 1")},
    "cmp": [{"a": _short(r.a), "b": _short(r.b), "ep": r.endpoint[:2], "diff": float(r.difference),
             "lo": float(r.ci_low), "hi": float(r.ci_high), "v": str(r.verdict).replace("@medium", "")}
            for r in comparison[comparison.endpoint.isin(["E1 layer S", "E2 layer 1"])].itertuples()],
    "layer1": _pivot(layer_1_rates),
    "decisions": _pivot(decisions),
    "cost": _cost.pivot_table(index="quantity", columns="condition", values="mean").to_dict(),
    "costci": {c: [g.ci_low.iloc[0], g.ci_high.iloc[0]] for c, g in _cost[_cost.quantity == "cost"].groupby("condition")},
}
# Skill graphs (as in openai-pipeline-test slides 10 and 13): per model, the mean score per check
# (property mean_score per figure, replicates pooled, mean over figures) and the share of sessions
# that invoked each skill.
_s = scores[scores["condition"].isin(ARMS)].dropna(subset=["mean_score"]).assign(condition=lambda f: f["condition"].map(_short))
_fig = _s.groupby(["condition", "check", "example"])["mean_score"].mean()
_ses = sessions[sessions["condition"].isin(ARMS)].assign(condition=lambda f: f["condition"].map(_short))
_entry = SOURCES[ARMS[0]][3]
_data["skills"] = {
    "entry": _entry, "checks": list(CHECKS), "shared": CLASSIFY,
    "score": {m: {**g.groupby("check").mean().to_dict(),
                  _entry: _s[_s.condition == m].groupby("example")["mean_score"].mean().mean()}
              for m, g in _fig.groupby("condition")},
    "invoked": {m: {**{c: g[c].mean() for c in CHECKS}, _entry: 1.0, CLASSIFY: (g["classify_calls"] > 0).mean()}
                for m, g in _ses.groupby("condition")},
    "sessions": _ses.groupby("condition").size().to_dict(),
}
(_out / "data.json").write_text(_json.dumps(_data, default=float))
_l = per_example_rate(layer_1, "layer1", ("correct_applicable", "correct_NA"), by=("replicate",))
_c = layer_1.groupby(["condition", "replicate", "example", "layer1"])["count"].sum().unstack(fill_value=0)
_l = _l.merge(pd.DataFrame({"correct": _c[["correct_applicable", "correct_NA"]].sum(axis=1), "total": _c.sum(axis=1)}).reset_index(),
              on=["condition", "replicate", "example"])
assert np.allclose(_l["rate"], _l["correct"] / _l["total"])
_l[_l.condition.isin(ARMS)].to_csv(_out / "e2_session.csv", index=False)
usage[usage.condition.isin(ARMS)].to_csv(_out / "usage_session.csv", index=False)
print("deck data written to", _out)
'''

def main():
    OUT.mkdir(exist_ok=True)
    nb = json.loads(NB.read_text())
    # after the cost cell, so `rows` is still the cost table
    idx = next(i for i, c in enumerate(nb["cells"]) if "concurrency recorded" in "".join(c["source"])) + 1
    nb["cells"].insert(idx, {"cell_type": "code", "metadata": {}, "source": DUMP, "outputs": [], "execution_count": None})
    scratch = NB_DIR / "_deck_scratch.ipynb"
    scratch.write_text(json.dumps(nb))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["jupyter", "nbconvert", "--to", "notebook", "--execute", scratch.name,
                            "--output", str(Path(tmp) / "out.ipynb"), "--ExecutePreprocessor.timeout=1200"],
                           cwd=NB_DIR, check=True, env={**os.environ, "DECK_DATA": str(OUT)})
    finally:
        scratch.unlink(missing_ok=True)

if __name__ == "__main__":
    main()
