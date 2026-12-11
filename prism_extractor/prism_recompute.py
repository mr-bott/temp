"""Recompute the statistics a Prism analysis reports, from the raw data in main.json (stdlib only).

two_way_rm   two-way ANOVA with one between factor (treatment) and repeated measures over rows (time):
             Interaction, Time, Treatment, Subjects (matching), Residual, with F and P.
lsd          'compare each group with the control, within each row' using Prism's pooled error term
             (SS_subjects + SS_residual) / (df_subjects + df_residual); individual P values, no adjustment.
adjust       Bonferroni / Sidak on top of those P values.
unpaired_t   Student t test with equal SD.
shortcut: balanced data only (same n per group, no missing values); Dunnett's test is not implemented.
"""
import math


def _betacf(a, b, x):
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / d if abs(d) > 1e-30 else 1e30
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d; d = 1 / d if abs(d) > 1e-30 else 1e30
        c = 1 + aa / c
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d; d = 1 / d if abs(d) > 1e-30 else 1e30
        c = 1 + aa / c
        de = d * c
        h *= de
        if abs(de - 1) < 1e-12:
            break
    return h


def ibeta(a, b, x):
    """Regularized incomplete beta function."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x))
    return bt * _betacf(a, b, x) / a if x < (a + 1) / (a + b + 2) else 1 - bt * _betacf(b, a, 1 - x) / b


def t_p2(t, df):
    """Two-tailed P of a Student t."""
    return ibeta(df / 2, 0.5, df / (df + t * t))


def f_p(f, d1, d2):
    """Upper-tail P of an F ratio."""
    return ibeta(d2 / 2, d1 / 2, d2 / (d2 + d1 * f))


def _data(table):
    data = {g["name"]: [a["values"] for a in g["animals"]] for g in table["groups"]}
    assert all(v is not None for g in data.values() for a in g for v in a), "missing values are not supported"
    assert len({len(g) for g in data.values()}) == 1, "unequal group sizes are not supported"
    return data


def two_way_rm(table):
    data = _data(table)
    names = list(data)
    T, G, n = len(table["x"]["values"]), len(names), len(data[names[0]])
    N = n * G
    allv = [v for g in data.values() for a in g for v in a]
    GM = sum(allv) / len(allv)
    gm = {g: sum(sum(a) for a in data[g]) / (n * T) for g in names}
    cm = {g: [sum(a[t] for a in data[g]) / n for t in range(T)] for g in names}
    tm = [sum(cm[g][t] for g in names) / G for t in range(T)]
    ss = {"Time": N * sum((m - GM) ** 2 for m in tm), "Treatment": T * n * sum((gm[g] - GM) ** 2 for g in names)}
    cells = n * sum((cm[g][t] - GM) ** 2 for g in names for t in range(T))
    ss["Interaction"] = cells - ss["Time"] - ss["Treatment"]
    ss["Subjects (matching)"] = T * sum((sum(a) / T - gm[g]) ** 2 for g in names for a in data[g])
    total = sum((v - GM) ** 2 for v in allv)
    ss["Residual"] = total - sum(ss.values())
    df = {"Interaction": (T - 1) * (G - 1), "Time": T - 1, "Treatment": G - 1,
          "Subjects (matching)": N - G, "Residual": (N - G) * (T - 1)}
    ms = {k: ss[k] / df[k] for k in ss}
    err = {"Interaction": "Residual", "Time": "Residual", "Treatment": "Subjects (matching)", "Subjects (matching)": "Residual"}
    rows = [{"source": k, "ss": ss[k], "df": df[k], "ms": ms[k], "pct_variation": 100 * ss[k] / total,
             "f": ms[k] / ms[err[k]], "df_n": df[k], "df_d": df[err[k]],
             "p": f_p(ms[k] / ms[err[k]], df[k], df[err[k]])} for k in err] + \
           [{"source": "Residual", "ss": ss["Residual"], "df": df["Residual"], "ms": ms["Residual"],
             "pct_variation": 100 * ss["Residual"] / total}]
    d_pool = df["Subjects (matching)"] + df["Residual"]
    return {"anova": rows, "means": cm, "n": n, "rows": table["x"]["values"],
            "pooled_error": (ss["Subjects (matching)"] + ss["Residual"]) / d_pool, "pooled_df": d_pool}


def lsd(res, control):
    """Individual (unadjusted) comparisons of every group with the control, row by row."""
    out = []
    se = math.sqrt(res["pooled_error"] * 2 / res["n"])
    for t, row in enumerate(res["rows"]):
        for g in res["means"]:
            if g != control:
                diff = res["means"][control][t] - res["means"][g][t]
                tt = diff / se
                out.append({"row": row, "comparison": f"{control} vs. {g}", "mean_difference": diff, "se": se,
                            "t": tt, "df": res["pooled_df"], "p": t_p2(tt, res["pooled_df"])})
    return out


def adjust(p, method, m):
    return min(1.0, p * m) if method == "bonferroni" else 1 - (1 - p) ** m if method == "sidak" else p


def stars(p):
    return "" if p >= 0.05 else "*" if p >= 0.01 else "**" if p >= 0.001 else "***" if p >= 0.0001 else "****"


def unpaired_t(a, b):
    na, nb = len(a), len(b)
    ma, mb = sum(a) / na, sum(b) / nb
    sp2 = (sum((x - ma) ** 2 for x in a) + sum((x - mb) ** 2 for x in b)) / (na + nb - 2)
    t = (ma - mb) / math.sqrt(sp2 * (1 / na + 1 / nb))
    return {"t": t, "df": na + nb - 2, "p": t_p2(t, na + nb - 2), "mean_a": ma, "mean_b": mb}
