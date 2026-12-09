# exp-12 @medium deck

`exp-12-medium-deck.html` is a self-contained HTML deck of the exp-12 main run (six models at
medium effort). Rebuild it from the repo root, in order:

```sh
uv run notebooks/exp-12-deck/extract.py        # runs exp-12-providers-medium.ipynb on a scratch copy -> data/*.csv, data/data.json
uv run notebooks/exp-12-deck/stats.py          # dependencies pinned in the script -> data/stats.json
uv run --no-project notebooks/exp-12-deck/build.py   # template.html + assets/ + data/ -> exp-12-medium-deck.html
```

- Charts, the skill graphs (slides 9-10), the statistics on slides 11-12 and the outcome bullet are filled from `data/`. All other slide
  text is fixed in `template.html`: check it by hand if the run data change.
- Slide 12 uses a binomial GEE (correct/total calls per session, clustered by figure), not a
  binomial GLMM, because R/lme4 is not installed here.
- `assets/` holds the logos and cover image taken from `pipeline-test-deck/openai-pipeline-test.pptx`.
