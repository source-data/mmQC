# /// script
# requires-python = ">=3.12"
# dependencies = ["pandas==3.0.5", "scipy==1.18.1", "statsmodels"]
# ///
"""Significance tests and mixed models for slides 9 and 10 of the exp-12 deck.

Reads data/e2_session.csv and data/usage_session.csv (from extract.py), writes data/stats.json.
Run:  uv run notebooks/exp-12-deck/stats.py   (dependencies pinned above)
"""
import json, sys, itertools, numpy as np, pandas as pd
from scipy import stats
import statsmodels.formula.api as smf
from statsmodels.stats.anova import AnovaRM
from statsmodels.stats.multitest import multipletests
from pathlib import Path
T = Path(__file__).resolve().parent / "data"
short = lambda x: x.replace('@medium','').replace('claude-','').replace('gpt-6.1-','').replace('gpt-6-','').replace('-5-5','')
e2 = pd.read_csv(f'{T}/e2_session.csv'); u = pd.read_csv(f'{T}/usage_session.csv')
for f in (e2, u): f['model'] = f.condition.map(short)
M = ['sol','terra','luna','opus','sonnet','haiku']
# per figure, replicates averaged (same unit as the preregistered comparison)
fig = e2.groupby(['model','example']).rate.mean().unstack(0)[M]
fig = fig.round(12)  # float noise from averaging would otherwise break rank ties
assert len(fig) == 37 and not fig.isna().any().any(), fig.shape
out = {'n_figures': len(fig)}
fr = stats.friedmanchisquare(*[fig[m] for m in M]); out['friedman'] = [fr.statistic, fr.pvalue]
long = fig.reset_index().melt(id_vars='example', var_name='model', value_name='e2')
an = AnovaRM(long, 'e2', 'example', within=['model']).fit().anova_table.iloc[0]
out['rm_anova'] = [an['F Value'], an['Num DF'], an['Den DF'], an['Pr > F']]
pairs = []
for a, b in itertools.combinations(M, 2):
    d = fig[a] - fig[b]; t = stats.ttest_rel(fig[a], fig[b]); w = stats.wilcoxon(fig[a], fig[b], zero_method='zsplit')
    pairs.append({'a': a, 'b': b, 'diff': d.mean(), 't': t.statistic, 'p': t.pvalue, 'pw': w.pvalue})
p = pd.DataFrame(pairs); p['holm'] = multipletests(p.p, method='holm')[1]; p['holm_w'] = multipletests(p.pw, method='holm')[1]
out['pairs'] = p.to_dict('records')
# mixed model on sessions: E2 ~ model + log cost + log time, random intercept per figure
s = e2.merge(u[['condition','replicate','example','cost','seconds']], on=['condition','replicate','example'])
assert len(s) == len(e2), (len(s), len(e2))
out['n_sessions'] = len(s)
s['log_cost'] = np.log10(s.cost); s['log_time'] = np.log10(s.seconds)
s['model'] = pd.Categorical(s.model, M)
fits = {}
for name, f in {'model': 'rate ~ C(model, Treatment("luna"))',
                'cost_time': 'rate ~ log_cost * log_time',
                'full': 'rate ~ C(model, Treatment("luna")) + log_cost + log_time'}.items():
    r = smf.mixedlm(f, s, groups=s.example).fit(reml=False)
    fits[name] = {'aic': r.aic, 'llf': r.llf, 'params': r.params.to_dict(), 'p': r.pvalues.to_dict(),
                  'ci': r.conf_int().values.tolist(), 'names': list(r.params.index), 'group_var': float(r.cov_re.iloc[0,0]), 'resid_var': float(r.scale)}
out['mixed'] = fits
out['lr_full_vs_model'] = [2*(fits['full']['llf']-fits['model']['llf']), stats.chi2.sf(2*(fits['full']['llf']-fits['model']['llf']), 2)]
# within-model: do costlier or slower sessions of the same model score higher? (centred per model)
for c in ('log_cost','log_time'): s[c+'_w'] = s[c] - s.groupby('model', observed=True)[c].transform('mean')
r = smf.mixedlm('rate ~ C(model) + log_cost_w + log_time_w', s, groups=s.example).fit(reml=False)
out['within'] = {k: [r.params[k], r.pvalues[k]] for k in ('log_cost_w','log_time_w')}
out['icc'] = fits['model']['group_var'] / (fits['model']['group_var'] + fits['model']['resid_var'])
json.dump(out, open(f'{T}/stats.json','w'), indent=1, default=float)
print(json.dumps({k: out[k] for k in ('friedman','rm_anova','lr_full_vs_model','within','icc')}, default=float, indent=1))
print(p.round(4).to_string())
for n, f in fits.items(): print(n, 'AIC', round(f['aic'],1)); [print('  ', k, round(v,4), round(f['p'][k],4)) for k, v in f['params'].items()]

# Slide 10: binomial model of correct/total calls per session, sessions clustered by figure.
# shortcut: GEE (exchangeable, robust SEs), not a binomial GLMM -- no R/lme4 here; refit with lme4+emmeans when R is available.
import statsmodels.api as sm
g = s.copy(); g['wrong'] = g.total - g.correct
gee = smf.gee('correct + wrong ~ C(model)', groups='example', data=g, family=sm.families.Binomial(),
              cov_struct=sm.cov_struct.Exchangeable()).fit()
names = list(gee.params.index); V = gee.cov_params().values; b = gee.params.values
def vec(m):  # contrast vector picking model m's log-odds (reference = first level, sol)
    v = np.zeros(len(names)); v[0] = 1
    if m != M[0]: v[names.index(f'C(model)[T.{m}]')] = 1
    return v
wald = gee.wald_test(np.eye(len(names))[1:], scalar=True)
out['gee_omnibus'] = [float(wald.statistic), len(names) - 1, float(wald.pvalue)]
rows = []
for a, c in itertools.combinations(M, 2):
    v = vec(a) - vec(c); est = v @ b; se = np.sqrt(v @ V @ v)
    rows.append({'a': a, 'b': c, 'log_or': est, 'or': np.exp(est), 'lo': np.exp(est - 1.96*se), 'hi': np.exp(est + 1.96*se),
                 'z': est/se, 'p': 2*stats.norm.sf(abs(est/se))})
gp = pd.DataFrame(rows); gp['holm'] = multipletests(gp.p, method='holm')[1]
out['gee_pairs'] = gp.to_dict('records')
out['gee_e2'] = {m: float(1/(1+np.exp(-(vec(m) @ b)))) for m in M}  # population-averaged E2 per model
json.dump(out, open(T / 'stats.json', 'w'), indent=1, default=float)
print('GEE omnibus', out['gee_omnibus']); print(gp.round(4).to_string()); print(out['gee_e2'])
