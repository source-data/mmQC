"""Build exp-12-medium-deck.html from template.html, assets/ and data/ (data.json, stats.json).

Charts are drawn in the page from data.json. Slides 9 and 10 and one outcome bullet are filled
from stats.json. Other slide text is fixed in template.html: edit it there if the data change.
Run:  uv run --no-project notebooks/exp-12-deck/build.py
"""
import base64, json
from pathlib import Path

HERE = Path(__file__).resolve().parent
D = HERE / "data"

def uri(name, mime):
    return f"data:{mime};base64," + base64.b64encode((HERE / "assets" / name).read_bytes()).decode()

def ci_row(label, key, fit):
    lo, hi = fit["ci"][fit["names"].index(key)]
    return f"<tr><td>{label}</td><td>{fit['params'][key]:+.4f}</td><td>[{lo:+.4f}, {hi:+.4f}]</td><td>{fit['p'][key]:.2f}</td></tr>"

def stats9(st):
    ct, lr, w = st["mixed"]["cost_time"], st["lr_full_vs_model"], st["within"]
    terms = ("log_cost", "log_time", "log_cost:log_time")
    if min(ct["p"][k] for k in terms) >= .05 and lr[1] >= .05:
        say = "paying more or waiting longer does not buy accuracy: once the figure is accounted for, cost and time tell us nothing about E2."
    else:
        say = "cost or time carries some information about E2 beyond the model used; see the coefficients for its direction."
    return f'''    <div class="takeaway"><b>In plain words:</b> {say}</div>
    <div class="box" style="font-size:14px;margin:4px 0 8px"><b>Linear mixed model</b> on {st['n_sessions']} sessions: E2 against log cost, log time and their interaction, with a random intercept per figure (ML fit).</div>
    <table class="stat" style="width:100%"><tr><th>E2 ~ cost × time + (1 | figure)</th><th>coef.</th><th>95% CI</th><th>p</th></tr>{ci_row('log10 cost', 'log_cost', ct)}{ci_row('log10 time', 'log_time', ct)}{ci_row('log10 cost × log10 time', 'log_cost:log_time', ct)}</table>
    <ul style="margin-top:10px">
      <li>Cost, time and their interaction do not predict E2 (all p ≥ {min(ct['p'][k] for k in terms):.2f}).</li>
      <li>Model + cost + time does not fit better than model alone: LR χ²(2) = {lr[0]:.2f}, p = {lr[1]:.2f}.</li>
      <li>Within one model, costlier or slower sessions do not score higher (p = {w['log_cost_w'][1]:.2f} cost, {w['log_time_w'][1]:.2f} time).</li>
      <li>The figure explains {st['icc'] * 100:.0f}% of E2 variance (ICC).</li>
    </ul>'''

def stats10(st, data):
    om, fr, pairs = st["gee_omnibus"], st["friedman"], st["gee_pairs"]
    n_raw = sum(p["p"] < .05 for p in pairs); n_holm = sum(p["holm"] < .05 for p in pairs)
    wins = [c["v"].split(": ")[1] for c in data["cmp"] if c["ep"] == "E2" and c["v"].startswith("both")]
    boot = "; ".join(f"{m.replace('claude-', '').replace('-5-5', '')} better than {wins.count(m)} model{'s' * (wins.count(m) > 1)}"
                     for m in dict.fromkeys(wins)) or "no model better on E2"
    if n_holm == 0 and om[2] >= .05:
        say = "no model is reliably more accurate than another at medium effort; the differences we see are within noise."
    elif n_holm == 0:
        say = "the models differ a little overall, but no single pair differs reliably once 15 comparisons are corrected for."
    else:
        say = f"{n_holm} pair(s) differ reliably even after correction (bold rows)."
    rows = "".join(f"<tr{' class=sig' if p['holm'] < .05 else ''}><td>{p['a']} vs {p['b']}</td><td>{p['or']:.2f}</td>"
                   f"<td>[{p['lo']:.2f}, {p['hi']:.2f}]</td><td>{p['p']:.3f}</td><td>{p['holm']:.2f}</td></tr>"
                   for p in sorted(pairs, key=lambda p: p["p"]))
    return f'''      </ul><div class="takeaway"><b>In plain words:</b> {say}</div><ul>
      <li><b>Binomial model</b> of correct / total applicability calls in {st['n_sessions']} sessions, clustered by figure (GEE, exchangeable, robust SEs).</li>
      <li>Model effect: Wald χ²({om[1]}) = {om[0]:.2f}, p = {om[2]:.2f}. Friedman on figure means agrees: p = {fr[1]:.3f}.</li>
      <li>Pairwise contrasts: {n_raw} pairs have p &lt; .05 uncorrected; {n_holm} survive Holm.</li>
      <li>The preregistered bootstrap (<a class="statlink" data-to="s-prereg" href="#">slide 6</a>) finds {boot}. It asks a different question (equivalence within ±0.02).</li>
    </ul>
    <table class="stat tight" style="width:100%;margin-top:6px"><tr><th>pair (E2)</th><th>odds ratio</th><th>95% CI</th><th>p</th><th>Holm</th></tr>{rows}</table></div>'''

def main():
    st = json.loads((D / "stats.json").read_text())
    h = (HERE / "template.html").read_text()
    fills = {
        "/*DATA*/null": (D / "data.json").read_text(),
        "LOGO_SMALL": uri("logo-small.svg", "image/svg+xml"), "LOGO_COVER": uri("logo-cover.svg", "image/svg+xml"),
        "COVER": uri("cover.jpg", "image/jpeg"),
        "{{STATS9}}": stats9(st), "{{STATS10}}": stats10(st, json.loads((D / "data.json").read_text())),
        "{{OUTCOME_STATS}}": f"    <li>Binomial model: no model effect (p = {st['gee_omnibus'][2]:.2f}), no pair survives Holm. "
                             f"Cost and time do not predict E2 (LR p = {st['lr_full_vs_model'][1]:.2f}).</li>",
    }
    for k, v in fills.items():  # LOGO_* before COVER: COVER is a substring of LOGO_COVER
        assert k in h, k
        h = h.replace(k, v)
    (HERE / "exp-12-medium-deck.html").write_text(h)
    print("wrote", HERE / "exp-12-medium-deck.html")

if __name__ == "__main__":
    main()
