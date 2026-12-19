"""Build the school-mapper dataset.

Joins DfE KS4 results (2023/24-2025/26), the January 2026 school census, Ofsted
outcomes, GIAS (the schools register), FFT Education Datalab's contextualised
Progress 8 (2023) and area context; fits the school-level contextual models;
writes docs/data/*.json and docs/data/schools.csv.

Run:  python3 pipeline/build.py     (after pipeline/fetch.py)
"""
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "docs" / "data"
OUT.mkdir(parents=True, exist_ok=True)

YEARS = ["202324", "202425", "202526"]
YL = {"202324": "2024", "202425": "2025", "202526": "2026"}  # exam summer


def num(s):
    return pd.to_numeric(s, errors="coerce")


# ----------------------------------------------------------------- geography
def osgb_to_wgs84(E, N):
    """OSGB36 easting/northing -> WGS84 lat/lon (Helmert; ~5 m accuracy)."""
    E = np.asarray(E, float)
    N = np.asarray(N, float)
    a, b = 6377563.396, 6356256.909
    F0, lat0, lon0 = 0.9996012717, math.radians(49), math.radians(-2)
    N0, E0 = -100000.0, 400000.0
    e2 = 1 - (b * b) / (a * a)
    n = (a - b) / (a + b)

    def M(lat):
        return b * F0 * (
            (1 + n + 1.25 * n**2 + 1.25 * n**3) * (lat - lat0)
            - (3 * n + 3 * n**2 + 2.625 * n**3) * np.sin(lat - lat0) * np.cos(lat + lat0)
            + (1.875 * n**2 + 1.875 * n**3) * np.sin(2 * (lat - lat0)) * np.cos(2 * (lat + lat0))
            - (35 / 24) * n**3 * np.sin(3 * (lat - lat0)) * np.cos(3 * (lat + lat0))
        )

    lat = lat0 + (N - N0) / (a * F0)
    for _ in range(8):
        lat = lat + (N - N0 - M(lat)) / (a * F0)
    s, c, t = np.sin(lat), np.cos(lat), np.tan(lat)
    nu = a * F0 / np.sqrt(1 - e2 * s**2)
    rho = a * F0 * (1 - e2) / (1 - e2 * s**2) ** 1.5
    eta2 = nu / rho - 1
    dE = E - E0
    VII = t / (2 * rho * nu)
    VIII = t / (24 * rho * nu**3) * (5 + 3 * t**2 + eta2 - 9 * t**2 * eta2)
    IX = t / (720 * rho * nu**5) * (61 + 90 * t**2 + 45 * t**4)
    X = 1 / (c * nu)
    XI = 1 / (c * 6 * nu**3) * (nu / rho + 2 * t**2)
    XII = 1 / (c * 120 * nu**5) * (5 + 28 * t**2 + 24 * t**4)
    XIIA = 1 / (c * 5040 * nu**7) * (61 + 662 * t**2 + 1320 * t**4 + 720 * t**6)
    lat = lat - VII * dE**2 + VIII * dE**4 - IX * dE**6
    lon = lon0 + X * dE - XI * dE**3 + XII * dE**5 - XIIA * dE**7
    # Airy 1830 -> cartesian -> Helmert -> GRS80
    s, c = np.sin(lat), np.cos(lat)
    nu = a / np.sqrt(1 - e2 * s**2)
    x, y, z = nu * c * np.cos(lon), nu * c * np.sin(lon), nu * (1 - e2) * s
    tx, ty, tz = 446.448, -125.157, 542.060
    sc = -20.4894e-6
    rx, ry, rz = (math.radians(v / 3600) for v in (0.1502, 0.2470, 0.8421))
    x2 = tx + (1 + sc) * x - rz * y + ry * z
    y2 = ty + rz * x + (1 + sc) * y - rx * z
    z2 = tz - ry * x + rx * y + (1 + sc) * z
    a2, b2 = 6378137.0, 6356752.3141
    e22 = 1 - (b2 * b2) / (a2 * a2)
    p = np.sqrt(x2**2 + y2**2)
    lat = np.arctan2(z2, p * (1 - e22))
    for _ in range(8):
        nu2 = a2 / np.sqrt(1 - e22 * np.sin(lat) ** 2)
        lat = np.arctan2(z2 + e22 * nu2 * np.sin(lat), p)
    return np.degrees(lat), np.degrees(np.arctan2(y2, x2))


# ---------------------------------------------------------------------- GIAS
gias = pd.read_csv(RAW / "gias" / "edubasealldata.csv", encoding="latin-1", low_memory=False, dtype=str)
gias["URN"] = gias["URN"].str.strip()
is_open = gias["EstablishmentStatus (name)"].isin(["Open", "Open, but proposed to close"])
open_urns = set(gias.loc[is_open, "URN"])

links = pd.read_csv(RAW / "gias" / "links.csv", encoding="latin-1", dtype=str)
succ = links[links.LinkType.str.startswith("Successor")].groupby("URN").LinkURN.apply(list).to_dict()


def current_urn(urn):
    """Follow successor links (academy conversions, mergers) to the open school."""
    seen = set()
    while urn not in open_urns and urn in succ and urn not in seen:
        seen.add(urn)
        nxt = [u for u in succ[urn] if u in open_urns] or succ[urn]
        urn = nxt[0]
    return urn


# outcode centroids (for "distance from" lookups in the tool, no geocoder needed)
g = gias[gias.Postcode.notna() & gias.Easting.notna() & (num(gias.Easting) > 0)].copy()
g["outcode"] = g.Postcode.str.strip().str.split().str[0].str.upper()
oc = g.assign(E=num(g.Easting), N=num(g.Northing)).groupby("outcode")[["E", "N"]].median()
olat, olon = osgb_to_wgs84(oc.E.values, oc.N.values)
outcodes = {k: [round(float(a), 4), round(float(b), 4)] for k, a, b in zip(oc.index, olat, olon)}
json.dump(outcodes, open(OUT / "outcodes.json", "w"), separators=(",", ":"))

# ----------------------------------------------------------------- KS4 perf
perf = pd.read_csv(RAW / "perf" / "ks4_perf.csv", dtype=str, low_memory=False)
info = pd.read_csv(RAW / "perf" / "ks4_info.csv", dtype=str)
MAINSTREAM = lambda s: ~s.str.contains("special|Independent|Further education", case=False, na=True)
# sex of entry as the performance tables record it (GIAS counts a co-ed nursery as "Mixed")
sexpol = info[info.time_period == "202526"].drop_duplicates("school_urn").set_index("school_urn").sex_policy
perf = perf[MAINSTREAM(perf.establishment_type_group)].copy()
info = info[MAINSTREAM(info.establishment_type_group)].copy()
perf["urn"] = perf.school_urn.map(current_urn)
info["urn"] = info.school_urn.map(current_urn)

NUMC = ["pupil_count", "attainment8_average", "progress8_average", "progress8_lower_95_ci",
        "progress8_upper_95_ci", "engmath_95_percent", "engmath_94_percent", "pupil_percent",
        "sci_triple_entering_percent", "lan_entering_percent", "progress8_pupil_count"]
for c in NUMC:
    perf[c] = num(perf[c])

BK = {
    "Total": "all", "Boys": "boys", "Girls": "girls", "Disadvantaged": "dis",
    "Not known to be disadvantaged": "nondis", "Known or believed to be other than English": "eal",
    "High prior attainment": "hpa", "Mid prior attainment": "mpa", "Low prior attainment": "lpa",
}
perf = perf[perf.breakdown.isin(BK)].copy()
perf["bk"] = perf.breakdown.map(BK)
# one row per (year, current urn, breakdown): keep the largest cohort where predecessors merged
perf = perf.sort_values("pupil_count", ascending=False).drop_duplicates(["time_period", "urn", "bk"])

rows = {}
for y in YEARS:
    p = perf[perf.time_period == y]
    w = p.pivot(index="urn", columns="bk", values=["pupil_count", "attainment8_average", "progress8_average", "progress8_lower_95_ci", "progress8_upper_95_ci"])
    t = p[p.bk == "all"].set_index("urn")
    d = pd.DataFrame(index=t.index)
    d["n"] = t.pupil_count
    d["a8"] = t.attainment8_average
    d["p8"] = t.progress8_average
    d["p8lo"] = t.progress8_lower_95_ci
    d["p8hi"] = t.progress8_upper_95_ci
    d["em5"] = t.engmath_95_percent
    d["em4"] = t.engmath_94_percent
    d["tri"] = t.sci_triple_entering_percent
    d["lang"] = t.lan_entering_percent
    pc, a8, p8 = w["pupil_count"], w["attainment8_average"], w["progress8_average"]
    for k in ["boys", "girls", "dis", "nondis", "eal", "hpa", "mpa", "lpa"]:
        if k in pc:
            d["pct_" + k] = 100 * pc[k].reindex(d.index) / d.n
            d["a8_" + k] = a8[k].reindex(d.index)
            d["p8_" + k] = p8[k].reindex(d.index)
            d["p8hw_" + k] = ((w["progress8_upper_95_ci"][k] - w["progress8_lower_95_ci"][k]) / 2).reindex(d.index)
    # a school that changed URN mid-period has two rows; keep the one that carries the data
    i = info[info.time_period == y].assign(_has=lambda t: num(t.sen_pupil_percent).notna().astype(int) + num(t.ks2_scaledscore_average).notna(),
                                           _n=lambda t: num(t.endks4_pupil_count))
    i = i.sort_values(["_has", "_n"]).drop_duplicates("urn", keep="last").set_index("urn")
    d["ks2"] = num(i.ks2_scaledscore_average).reindex(d.index)
    d["sen"] = num(i.sen_pupil_percent).reindex(d.index)
    d["ehcp"] = num(i.sen_with_ehcp_pupil_percent).reindex(d.index)
    rows[y] = d[d.n.notna() & d.a8.notna()]

# ------------------------------------------------------------ school census
cen = pd.read_csv(RAW / "census" / "spc_secondary.csv", dtype=str)
cen["urn"] = cen.school_urn.map(current_urn)
cen["cnt"] = num(cen.pupil_count)
# year-group rows only come split by sex and full/part-time, so sum those
yg = cen[(cen.breakdown_topic == "National curriculum year") & cen.sex.isin(["Male", "Female"])
         & cen.attendance_pattern.isin(["Full-time", "Part-time"])]
yg = yg.pivot_table(index="urn", columns="breakdown", values="cnt", aggfunc="sum")
cen = cen[(cen.attendance_pattern == "Total") & (cen.sex == "Total")].copy()
eth = cen[cen.breakdown_topic == "Ethnicity minor"].pivot_table(index="urn", columns="breakdown", values="cnt", aggfunc="sum")
ETH = {
    "wb": ["White British"],
    "wo": ["Irish", "Any other White background"],
    "grt": ["Traveller of Irish heritage", "Gypsy / Roma"],
    "mwbc": ["White and Black Caribbean"],
    "mwba": ["White and Black African"],
    "mwa": ["White and Asian"],
    "mo": ["Any other Mixed background"],
    "ind": ["Indian"], "pak": ["Pakistani"], "ban": ["Bangladeshi"], "chi": ["Chinese"],
    "ao": ["Any other Asian background"],
    "bc": ["Caribbean"], "ba": ["African"], "bo": ["Any other Black background"],
    "oth": ["Any other ethnic group"],
}
e = pd.DataFrame({k: eth[v].sum(axis=1) for k, v in ETH.items()})
classified = e.sum(axis=1)
e = 100 * e.div(classified, axis=0)
e = e[classified >= 50]
e["mixed"] = e[["mwbc", "mwba", "mwa", "mo"]].sum(axis=1)
e["asian"] = e[["ind", "pak", "ban", "chi", "ao"]].sum(axis=1)
e["black"] = e[["bc", "ba", "bo"]].sum(axis=1)
e["white_other"] = e[["wo", "grt"]].sum(axis=1)
big = e[["wb", "white_other", "mixed", "asian", "black", "oth"]] / 100
e["diversity"] = 100 * (1 - (big**2).sum(axis=1))  # chance two random pupils differ in broad group
e["largest"] = big.max(axis=1) * 100


def cen_val(topic, breakdown, col="cnt"):
    x = cen[(cen.breakdown_topic == topic) & (cen.breakdown == breakdown)]
    return x.groupby("urn")[col].sum()


cen["pct"] = num(cen.pupil_percent)
census = pd.DataFrame({
    "roll": cen_val("Total", "Total"),
    "y7": yg["Year group 7"],
    "y12": yg["Year group 12"],
    "fsm": cen[(cen.breakdown_topic == "Free school meal status") & (cen.breakdown == "FSM eligible")].groupby("urn").pct.max(),
    "eal_school": cen[(cen.breakdown_topic == "First language") & (cen.breakdown == "First language other than English")].groupby("urn").pct.max(),
}).join(e, how="left")

# ------------------------------------------------------- contextual models
# Predictors: cohort disadvantage, EAL, sex mix, SEN, prior attainment; whole-school
# ethnic mix. Weighted least squares at school level, weights = cohort size.
ETHV = ["wo", "grt", "mwbc", "mwba", "mwa", "mo", "ind", "pak", "ban", "chi", "ao", "bc", "ba", "bo", "oth"]
ref = rows["202324"]  # the last cohort with KS2 results (and so the last Progress 8)
prior = pd.DataFrame({"ks2_ref": ref.ks2, "hpa_ref": ref.pct_hpa, "lpa_ref": ref.pct_lpa})


def design(d, use_prior):
    X = pd.DataFrame(index=d.index)
    X["const"] = 1.0
    X["dis"] = d.pct_dis / 100
    X["dis2"] = X.dis**2
    X["eal"] = d.pct_eal.fillna(0) / 100
    X["girls"] = d.pct_girls.fillna(0) / 100
    X["sen"] = d.sen / 100
    ee = census[ETHV].reindex(d.index) / 100
    for k in ETHV:
        X["eth_" + k] = ee[k]
    X["dis_x_wb"] = X.dis * (census.wb.reindex(d.index) / 100)
    X["dis_x_eal"] = X.dis * X.eal
    if use_prior == "cohort":
        k = d.ks2 - 104
        X["ks2"], X["ks2sq"] = k, k**2
    elif use_prior == "proxy":
        pr = prior.reindex(d.index)
        k = pr.ks2_ref - 104
        X["ks2"], X["ks2sq"] = k, k**2
        X["hpa"] = pr.hpa_ref / 100
        X["lpa"] = pr.lpa_ref / 100
    return X


def fit(d, ycol, use_prior, min_n=30):
    X = design(d, use_prior)
    y = d[ycol]
    ok = X.notna().all(axis=1) & y.notna()
    train = ok & (d.n >= min_n)
    w = np.sqrt(d.n[train].values)
    beta, *_ = np.linalg.lstsq(X[train].values * w[:, None], y[train].values * w, rcond=None)
    pred = pd.Series(X[ok].values @ beta, index=X.index[ok])
    resid = (y[ok] - pred)
    yt, pt, wt = y[train].values, pred[train].values, d.n[train].values
    r2 = 1 - np.sum(wt * (yt - pt) ** 2) / np.sum(wt * (yt - np.average(yt, weights=wt)) ** 2)
    # 5-fold cross-validated R2 (guards against overfitting with ~25 predictors)
    idx = np.arange(train.sum())
    rng = np.random.default_rng(0)
    rng.shuffle(idx)
    Xt = X[train].values
    cvp = np.zeros(len(idx))
    for f in range(5):
        te = idx[f::5]
        tr = np.setdiff1d(idx, te)
        b, *_ = np.linalg.lstsq(Xt[tr] * w[tr, None], yt[tr] * w[tr], rcond=None)
        cvp[te] = Xt[te] @ b
    cv = 1 - np.sum(wt * (yt - cvp) ** 2) / np.sum(wt * (yt - np.average(yt, weights=wt)) ** 2)
    return resid, pred, {"n_schools": int(train.sum()), "r2": round(float(r2), 3), "cv_r2": round(float(cv), 3),
                         "resid_sd": round(float(np.sqrt(np.average((yt - pt) ** 2, weights=wt))), 3),
                         "coef": {c: round(float(b), 3) for c, b in zip(X.columns, beta)}}


models = {}
ctx = pd.DataFrame()
# 2024: Progress 8 (already adjusted for each pupil's KS2) further adjusted for context
r, _, models["p8_2024"] = fit(rows["202324"], "p8", "cohort")
ctx["cp8_24"] = r
# 2024-2026: Attainment 8 adjusted for context. 2025 and 2026 cohorts have no KS2 results
# (SATs were cancelled in 2020 and 2021), so the school's 2024 intake profile stands in.
r, _, models["a8_2024"] = fit(rows["202324"], "a8", "cohort")
ctx["ca8_24"] = r / 10
for y in ["202425", "202526"]:
    r, _, models["a8_" + YL[y]] = fit(rows[y], "a8", "proxy")
    ctx = ctx.join((r / 10).rename("ca8_" + YL[y][2:]), how="outer")

# FFT Education Datalab contextualised Progress 8, 2023 (pupil-level model)
fft = pd.read_excel(RAW / "fft" / "annex-1.xlsx", header=5).dropna(axis=1, how="all")
fft.columns = ["laestab", "name", "trust", "la", "a8_23", "a8n", "p8_23", "cp8_23", "n_23"]
fft["laestab"] = fft.laestab.astype(int).astype(str)
lae = pd.concat([info[["school_laestab", "urn"]].rename(columns={"school_laestab": "laestab"}),
                 gias.assign(laestab=gias["LA (code)"] + gias["EstablishmentNumber"].fillna(""),
                             urn=gias.URN.map(current_urn))[["laestab", "urn"]]]).drop_duplicates("laestab")
fft = fft.merge(lae, on="laestab", how="left").dropna(subset=["urn"]).sort_values("n_23").drop_duplicates("urn", keep="last").set_index("urn")
ctx = ctx.join(fft[["a8_23", "p8_23", "cp8_23", "n_23"]], how="outer")

# composite: grades per subject above/below what similar schools achieve
W = {"cp8_23": 0.20, "cp8_24": 0.30, "ca8_25": 0.25, "ca8_26": 0.25}
num_, den_ = 0, 0
for k, wgt in W.items():
    v = ctx[k]
    num_ = num_ + v.fillna(0) * wgt
    den_ = den_ + v.notna() * wgt
ctx["va"] = (num_ / den_).where(den_ >= 0.45)
ctx["va_years"] = ctx[list(W)].notna().sum(axis=1)


def corr(a, b):
    ok = a.notna() & b.notna()
    return round(float(np.corrcoef(a[ok], b[ok])[0, 1]), 3), int(ok.sum())


validation = {
    "my_cp8_2024_vs_fft_cp8_2023": corr(ctx.cp8_24, ctx.cp8_23),
    "raw_p8_2024_vs_raw_p8_2023": corr(rows["202324"].p8.reindex(ctx.index), ctx.p8_23),
    "raw_p8_2023_vs_fft_cp8_2023": corr(ctx.p8_23, ctx.cp8_23),
    "raw_p8_2024_vs_my_cp8_2024": corr(rows["202324"].p8.reindex(ctx.index), ctx.cp8_24),
    "cp8_2024_vs_ca8_2024": corr(ctx.cp8_24, ctx.ca8_24),
    "cp8_2024_vs_ca8_2025": corr(ctx.cp8_24, ctx.ca8_25),
    "ca8_2025_vs_ca8_2026": corr(ctx.ca8_25, ctx.ca8_26),
    "fft_cp8_2023_vs_ca8_2026": corr(ctx.cp8_23, ctx.ca8_26),
}

# -------------------------------------------------------------------- Ofsted
of = pd.read_csv(RAW / "ofsted" / "latest.csv", encoding="utf-8-sig", dtype=str, low_memory=False)
of["urn"] = of.URN.map(current_urn)
of = of.drop_duplicates("urn").set_index("urn")
RC = {"Exceptional": 5, "Strong standard": 4, "Expected standard": 3, "Needs attention": 2, "Urgent improvement": 1}
RC_AREAS = {"Achievement": "ach", "Curriculum and teaching": "cur", "Attendance and behaviour": "beh",
            "Personal development and wellbeing": "pd", "Leadership and governance": "lead", "Inclusion": "inc"}
OE = {"1": "Outstanding", "2": "Good", "3": "Requires improvement", "4": "Inadequate"}
OE_AREAS = {"Latest OEIF quality of education": "qe", "Latest OEIF behaviour and attitudes": "ba",
            "Latest OEIF personal development": "pdv", "Latest OEIF effectiveness of leadership and management": "lm"}


base = pd.read_csv(RAW / "ofsted" / "aug2024.csv", encoding="latin-1", dtype=str, low_memory=False)
base["urn"] = base.URN.map(current_urn)
base = base.drop_duplicates("urn").set_index("urn")


def pdate(s):
    return pd.to_datetime(s, format="%d/%m/%Y", errors="coerce")


def ofsted_row(r, b):
    o = {}
    rc_date, oe_date = pdate(r.get("Inspection start date")), pdate(r.get("Inspection start date of latest OEIF graded inspection"))
    ug_date = pdate(r.get("Date of latest ungraded inspection"))
    grades = {v: RC.get(r.get(k)) for k, v in RC_AREAS.items()}
    if pd.notna(rc_date) and any(grades.values()):
        vals = [g for g in grades.values() if g]
        o["of_type"] = "card"
        o["of_date"] = rc_date.strftime("%Y-%m")
        o["of_grades"] = {k: g for k, g in grades.items() if g}
        o["of_score"] = round((sum(vals) / len(vals) - 1) / 4, 3)
        o["of_safe"] = r.get("Safeguarding standards")
    elif pd.notna(oe_date):
        sub = {v: int(r[k]) for k, v in OE_AREAS.items() if str(r.get(k)) in OE}
        overall = r.get("Latest OEIF overall effectiveness")
        o["of_type"] = "oeif"
        o["of_date"] = oe_date.strftime("%Y-%m")
        o["of_overall"] = int(overall) if overall in OE else None
        o["of_grades"] = sub
        basis = [int(overall)] if overall in OE else list(sub.values())
        if basis:
            o["of_score"] = round(float(np.interp(sum(basis) / len(basis), [1, 2, 3, 4], [1.0, 0.62, 0.3, 0.0])), 3)
    if b is not None and b.get("Overall effectiveness") in OE:
        b_date = pdate(b.get("Inspection start date"))
        if pd.notna(b_date) and (not o.get("of_date") or b_date.strftime("%Y-%m") > o["of_date"]):
            ov = int(b["Overall effectiveness"])
            o = {"of_type": "oeif", "of_date": b_date.strftime("%Y-%m"), "of_overall": ov, "of_grades": {},
                 "of_score": round(float(np.interp(ov, [1, 2, 3, 4], [1.0, 0.62, 0.3, 0.0])), 3)}
    if pd.notna(ug_date) and (not o.get("of_date") or ug_date.strftime("%Y-%m") > o["of_date"]):
        o["of_ungraded"] = [ug_date.strftime("%Y-%m"), r.get("Ungraded inspection overall outcome")]
    if isinstance(r.get("Most recent category of concern"), str):
        o["of_concern"] = r.get("Most recent category of concern")
    return o


# ------------------------------------------------------- A levels (16 to 18)
# Value added compares A-level grades with students nationally who had the same GCSE
# results. It is the one controlled measure published for private schools as well.
k5 = pd.read_csv(RAW / "ks5" / "perf.csv", dtype=str, low_memory=False)
k5 = k5[(k5.exam_cohort == "A level") & (k5.disadvantage_status == "Total")].copy()
k5["urn"] = k5.school_urn.map(current_urn)
for c in ["end1618_student_count", "aps_per_entry", "value_added", "aab_percent", "value_added_lower_ci", "value_added_upper_ci"]:
    k5[c] = num(k5[c])
k5 = k5[k5.aps_per_entry.notna()].sort_values("end1618_student_count", ascending=False).drop_duplicates(["time_period", "urn"])
K5Y = ["202324", "202425"]  # value added was not published for 2022/23
k5va = k5.pivot(index="urn", columns="time_period", values="value_added").reindex(columns=K5Y)
k5n = k5.pivot(index="urn", columns="time_period", values="end1618_student_count").reindex(columns=K5Y)
k5last = k5[k5.time_period == K5Y[-1]].set_index("urn")


def town(v):
    """GIAS town, with ALL-CAPS entries put into title case."""
    v = clean(v)
    return v.title() if v and v.isupper() else v


def alevel(u):
    """A-level fields for one school: three-year value added (student-weighted) and latest results."""
    if u not in k5va.index:
        return {}
    v, n = k5va.loc[u], k5n.loc[u].fillna(0)
    ok = v.notna() & (n > 0)
    o = {"al_vay": [r1(x, 2) for x in v]}
    if ok.any():
        o["al_va"] = r1(float((v[ok] * n[ok]).sum() / n[ok].sum()), 2)
    if u in k5last.index:
        L5 = k5last.loc[u]
        o.update({"al_aps": r1(L5.aps_per_entry), "al_grade": clean(L5.aps_per_entry_grade), "al_aab": r1(L5.aab_percent), "al_n": r1(L5.end1618_student_count, 0)})
        if pd.notna(L5.value_added_lower_ci) and pd.notna(L5.value_added_upper_ci):
            o["al_ci"] = [r1(L5.value_added_lower_ci, 2), r1(L5.value_added_upper_ci, 2)]
        band = clean(L5.progress_banding)
        if band and band != "z":
            o["al_band"] = band
    return o


# ---------------------------------------------------------------- area data
ts = pd.read_csv(RAW / "area" / "ts021.csv")
ts = ts.pivot(index="GEOGRAPHY_CODE", columns="C2021_ETH_20_NAME", values="OBS_VALUE")
tot = ts["Total: All usual residents"]
area = pd.DataFrame({
    "area_mixed": 100 * ts["Mixed or Multiple ethnic groups"] / tot,
    "area_white": 100 * ts["White"] / tot,
})
eu = pd.read_csv(RAW / "area" / "euref.csv")
lad_now = gias.loc[is_open, ["DistrictAdministrative (code)", "DistrictAdministrative (name)"]].drop_duplicates().dropna()
lad_name = dict(zip(lad_now.iloc[:, 0], lad_now.iloc[:, 1]))
# 2016 counting areas -> today's districts (unitary reorganisations since 2016)
MERGED = {
    "Dorset": ["East Dorset", "North Dorset", "Purbeck", "West Dorset", "Weymouth and Portland"],
    "Folkestone and Hythe": ["Shepway"],
    "Bournemouth, Christchurch and Poole": ["Bournemouth", "Christchurch", "Poole"],
    "Buckinghamshire": ["Aylesbury Vale", "Chiltern", "South Bucks", "Wycombe"],
    "East Suffolk": ["Suffolk Coastal", "Waveney"],
    "West Suffolk": ["Forest Heath", "St Edmundsbury"],
    "Somerset West and Taunton": ["Taunton Deane", "West Somerset"],
    "Somerset": ["Mendip", "Sedgemoor", "South Somerset", "Taunton Deane", "West Somerset"],
    "North Northamptonshire": ["Corby", "East Northamptonshire", "Kettering", "Wellingborough"],
    "West Northamptonshire": ["Daventry", "Northampton", "South Northamptonshire"],
    "Cumberland": ["Allerdale", "Carlisle", "Copeland"],
    "Westmorland and Furness": ["Barrow-in-Furness", "Eden", "South Lakeland"],
    "North Yorkshire": ["Craven", "Hambleton", "Harrogate", "Richmondshire", "Ryedale", "Scarborough", "Selby"],
}
eu_by_name = eu.set_index("Area")[["Remain", "Leave"]]
remain = {}
norm = lambda s: s.lower().replace(",", "").replace(" city of", "").replace("the ", "").replace("-", " ").replace("&", "and").strip()
eu_norm = {norm(k): k for k in eu_by_name.index}
for code, name in lad_name.items():
    parts = MERGED.get(name) or ([eu_norm[norm(name)]] if norm(name) in eu_norm else [])
    parts = [p for p in parts if p in eu_by_name.index]
    if parts:
        s = eu_by_name.loc[parts].sum()
        remain[code] = round(100 * s.Remain / (s.Remain + s.Leave), 1)

# ------------------------------------------------------------------ assemble
latest = rows["202526"]
gi = gias[is_open].drop_duplicates("URN").set_index("URN")
keep = [u for u in latest.index if u in gi.index]
lat, lon = osgb_to_wgs84(num(gi.loc[keep, "Easting"]).values, num(gi.loc[keep, "Northing"]).values)
geo = pd.DataFrame({"lat": lat, "lon": lon}, index=keep)
ilatest = info[info.time_period == "202526"].drop_duplicates("urn").set_index("urn")


def r1(v, nd=1):
    if v is None or pd.isna(v) or (isinstance(v, float) and math.isinf(v)):
        return None
    return int(round(float(v))) if nd == 0 else round(float(v), nd)


def clean(s):
    return None if not isinstance(s, str) or s.strip() in ("", "Not applicable", "Does not apply", "None") else s.strip()


schools = []
for u in keep:
    g_ = gi.loc[u]
    if not (num(pd.Series([g_.get("Easting")]))[0] > 0):
        continue
    low, high = num(pd.Series([g_["StatutoryLowAge"], g_["StatutoryHighAge"]]))
    L = latest.loc[u]
    lad = g_.get("DistrictAdministrative (code)")
    s = {
        "urn": u,
        "name": g_["EstablishmentName"],
        "la": g_.get("LA (name)"),
        "lad": lad,
        "district": g_.get("DistrictAdministrative (name)"),
        "region": g_.get("GOR (name)"),
        "town": town(g_.get("Town")),
        "pc": clean(g_.get("Postcode")),
        "lat": round(float(geo.lat[u]), 5),
        "lon": round(float(geo.lon[u]), 5),
        "type": g_.get("TypeOfEstablishment (name)"),
        "trust": clean(g_.get("Trusts (name)")),
        "sex": g_.get("Gender (name)"),
        "adm": "Selective" if g_.get("AdmissionsPolicy (name)") == "Selective" or ilatest.school_admission_type.get(u) == "Selective schools" else "Non-selective",
        "sel_area": bool(ilatest.school_admission_type.get(u) == "Non-selective schools in highly selective areas"),
        "faith": clean(g_.get("ReligiousCharacter (name)")),
        "low": r1(low, 0), "high": r1(high, 0),
        "sixth": bool(high and high >= 18),
        "boarders": clean(g_.get("Boarders (name)")) not in (None, "No boarders"),
        "web": clean(g_.get("SchoolWebsite")),
        "cap": r1(num(pd.Series([g_.get("SchoolCapacity")]))[0], 0),
    }
    for y in YEARS:
        if u in rows[y].index:
            R = rows[y].loc[u]
            yy = YL[y][2:]
            s["n" + yy] = r1(R.n, 0)
            s["a8_" + yy] = r1(R.a8)
            s["em5_" + yy] = r1(R.em5)
            s["dis" + yy] = r1(R.pct_dis)
            for k in ["boys", "dis", "nondis"]:
                s[f"a8{k}_{yy}"] = r1(R.get("a8_" + k))
            if y == "202324":
                s["p8_24"] = r1(R.p8, 2)
                s["p8ci_24"] = [r1(R.p8lo, 2), r1(R.p8hi, 2)]
                for k in ["boys", "nondis", "dis", "hpa", "mpa", "lpa"]:
                    s[f"p8{k}_24"] = r1(R.get("p8_" + k), 2)
                # half-width of the 95% interval for each group's Progress 8: a third of a year group is a small sample
                g = {k: r1(R.get("p8hw_" + k), 2) for k in ["lpa", "mpa", "hpa", "dis", "nondis"]}
                if any(v is not None for v in g.values()):
                    s["p8g_24"] = {k: v for k, v in g.items() if v is not None}
                s["ks2_24"] = r1(R.ks2)
                s["hpa_24"] = r1(R.get("pct_hpa"))
    s["em4"] = r1(L.em4)
    s["tri"] = r1(L.tri)
    s["lang"] = r1(L.lang)
    s["eal_coh"] = r1(L.pct_eal)
    s["sen"] = r1(L.sen)
    if u in ctx.index:
        C = ctx.loc[u]
        for k in ["cp8_23", "cp8_24", "ca8_24", "ca8_25", "ca8_26", "va", "p8_23"]:
            s[k] = r1(C[k], 2)
        s["va_years"] = int(C.va_years)
    if u in census.index:
        c = census.loc[u]
        s["roll"] = r1(c.roll, 0)
        s["y7"] = r1(c.y7, 0)
        s["y12"] = r1(c.y12, 0)
        s["fsm"] = r1(c.fsm)
        s["eal"] = r1(c.eal_school)
        if pd.notna(c.get("wb")):
            s["eth"] = {k: r1(c[k]) for k in ["wb", "white_other", "mixed", "asian", "black", "oth"]}
            s["mix"] = {k: r1(c[k]) for k in ["mwbc", "mwba", "mwa", "mo"]}
            s["ethd"] = {k: r1(c[k]) for k in ["ind", "pak", "ban", "chi", "ao", "bc", "ba", "bo"]}
            s["mixed"] = r1(c.mixed)
            s["diversity"] = r1(c.diversity, 0)
            s["largest"] = r1(c.largest, 0)
    if u in of.index:
        s.update(ofsted_row(of.loc[u], base.loc[u] if u in base.index else None))
    s.update(alevel(u))
    if lad in area.index:
        s["area_mixed"] = r1(area.area_mixed[lad])
        s["area_white"] = r1(area.area_white[lad])
    if lad in remain:
        s["remain"] = remain[lad]
    schools.append({k: v for k, v in s.items() if v is not None and not (isinstance(v, float) and math.isnan(v))})

# ------------------------------------------------- admissions and catchment
# First preferences and offers by school (DfE). No national dataset records the last
# distance offered, so it is estimated:
#   floor  = radius that would fill the school if every nearby child took a place,
#            from the Year 7 offers of the eight nearest schools
#   reach  = a * floor * (first preferences per place) ^ b
# with a and b fitted to cut-off distances that councils have published
# (pipeline/catchment_calibration.csv). A school with a published distance shows that
# instead ("cp"); the estimate is only for schools without one.
import zipfile  # noqa: E402

AD_YEARS = ["202425", "202526", "202627"]
adm_meta = None
azip = RAW / "admissions" / "all.zip"
if azip.exists():
    with zipfile.ZipFile(azip) as z:
        ad = pd.read_csv(z.open([n for n in z.namelist() if "SchoolLevel" in n][0]), dtype=str, encoding="utf-8-sig")
    ad = ad[(ad.school_phase == "Secondary") & ad.time_period.isin(AD_YEARS) & (ad.entry_year == "7")].copy()
    ad["urn"] = ad.school_urn.map(current_urn)
    for c in ["total_number_places_offered", "times_put_as_1st_preference", "number_preferred_offers"]:
        ad[c] = num(ad[c])
    ad = ad[ad.total_number_places_offered > 0].sort_values("total_number_places_offered").drop_duplicates(["time_period", "urn"], keep="last")
    piv = {c: ad.pivot(index="urn", columns="time_period", values=c).reindex(columns=AD_YEARS)
           for c in ["total_number_places_offered", "times_put_as_1st_preference", "number_preferred_offers"]}
    off, f1, pref = (piv[c] for c in ["total_number_places_offered", "times_put_as_1st_preference", "number_preferred_offers"])
    Y = AD_YEARS[-1]
    by_urn = {s["urn"]: s for s in schools}
    for s in schools:
        u = s["urn"]
        if u not in off.index or pd.isna(off.at[u, Y]) or pd.isna(f1.at[u, Y]):
            continue
        s["ad_off"], s["ad_f1"] = int(off.at[u, Y]), int(f1.at[u, Y])
        s["ad_q"] = [r1(f1.at[u, y] / off.at[u, y], 2) if pd.notna(off.at[u, y]) and pd.notna(f1.at[u, y]) else None for y in AD_YEARS]
        # children placed here who had not asked for it: the school had room for everyone who applied
        s["ad_spare"] = bool(pd.notna(pref.at[u, Y]) and pref.at[u, Y] < 0.995 * off.at[u, Y])
        s["_spare"] = {y: bool(pd.notna(pref.at[u, y]) and pd.notna(off.at[u, y]) and pref.at[u, y] < 0.995 * off.at[u, y]) for y in AD_YEARS}
        s["_q"] = dict(zip(AD_YEARS, s["ad_q"]))
    pool = [s for s in schools if s.get("low") is not None and s["low"] <= 11 and "ad_off" in s]
    la_, lo_ = np.radians([s["lat"] for s in pool]), np.radians([s["lon"] for s in pool])
    offs = np.array([s["ad_off"] for s in pool], dtype=float)
    K = 8
    for i, s in enumerate(pool):
        h = np.sin((la_ - la_[i]) / 2) ** 2 + np.cos(la_[i]) * np.cos(la_) * np.sin((lo_ - lo_[i]) / 2) ** 2
        dkm = 2 * 6371 * np.arcsin(np.sqrt(h))
        o = np.argsort(dkm)[:K + 1]
        R = dkm[o[-1]]
        density = (offs[o].sum() - offs[o[-1]] / 2) / (math.pi * R * R)  # Year 7 children per square km
        s["_floor"] = math.sqrt(offs[i] / (math.pi * density)) * (1 if s.get("sex") == "Mixed" else math.sqrt(2))
    cal = pd.read_csv(ROOT / "pipeline" / "catchment_calibration.csv", dtype={"urn": str})
    cal = cal[cal.urn.isin(by_urn)]
    cal["ay"] = [f"{y}{(y + 1) % 100:02d}" for y in cal.year]
    for r in cal.itertuples():
        by_urn[r.urn]["cp"] = {"km": r1(r.km, 2), "y": int(r.year), "by": r.la, **({"hi": r1(r.km_max, 2)} if pd.notna(r.km_max) else {})}
    # fit only where a single distance decided the last place: not banded, all-through, faith or
    # selective schools, and not schools that had room for everyone that year
    def fits(r):
        s = by_urn[r.urn]
        return ("_floor" in s and pd.isna(r.km_max) and s["low"] >= 11 and not s.get("faith") and s.get("adm") != "Selective"
                and s["_q"].get(r.ay) and not s["_spare"].get(r.ay))
    cal = cal[[fits(r) for r in cal.itertuples()]]
    cy = np.log([k / by_urn[u]["_floor"] for u, k in zip(cal.urn, cal.km)])
    cx = np.column_stack([np.ones(len(cal)), np.log([by_urn[u]["_q"][y] for u, y in zip(cal.urn, cal.ay)])])
    coef = np.linalg.lstsq(cx, cy, rcond=None)[0]
    loo = []
    for i in range(len(cal)):
        m = np.arange(len(cal)) != i
        loo.append(cy[i] - cx[i] @ np.linalg.lstsq(cx[m], cy[m], rcond=None)[0])
    loo = np.array(loo)
    for (u, n_, la__, k), e in zip(zip(cal.urn, cal.name, cal.la, cal.km), loo):
        print(f"   {n_[:36]:36s} {la__:10s} q {by_urn[u]['_q'][cal.ay[cal.urn == u].iloc[0]]:.2f} floor {by_urn[u]['_floor']:.2f} actual {k:.2f} predicted {k / math.exp(e):.2f}")
    aloo = np.abs(loo)
    adm_meta = {"n": len(cal), "areas": sorted(cal.la.unique()), "a": r1(float(math.exp(coef[0])), 2), "b": r1(float(coef[1]), 2),
                "typical_error_pct": int(round(100 * (math.exp(float(np.median(aloo))) - 1))),
                "within_half": r1(float(np.mean(aloo < math.log(1.5))), 2), "within_double": r1(float(np.mean(aloo < math.log(2))), 2),
                "worst": r1(float(math.exp(aloo.max())), 1), "published": int(sum("cp" in s for s in schools))}
    print("catchment model:", adm_meta)
    n_est = 0
    for s in pool:
        fl = s.pop("_floor")
        # no estimate where distance is not what decides: room for all, entry by test, faith criteria
        # first, or an all-through school whose own primary pupils move up first
        if s["ad_spare"] or s.get("adm") == "Selective" or s.get("faith") or s["ad_f1"] <= 0 or s["low"] < 11:
            continue
        s["catch"] = r1(float(math.exp(coef[0]) * fl * (s["ad_f1"] / s["ad_off"]) ** coef[1]), 2)
        n_est += 1
    for s in schools:
        s.pop("_spare", None), s.pop("_q", None), s.pop("_floor", None)
    print("admissions matched", sum("ad_off" in s for s in schools), "| catchment estimates", n_est, "| room for all", sum(bool(s.get("ad_spare")) for s in schools))

# ------------------------------------------------- who stays: year-group shrinkage and exclusions
# A pupil who leaves before the January of Year 11 does not count in a school's GCSE results.
# Track each year group through the January censuses, and add the DfE's exclusion figures.
stay_meta = None
c22f, c25f, exf = RAW / "census" / "school_2022.csv", RAW / "census" / "school_2025.csv", RAW / "exclusions" / "school.csv"
if c22f.exists() and c25f.exists() and exf.exists():
    def year_groups(path, urncol):
        d = pd.read_csv(path, dtype=str, encoding="utf-8-sig", encoding_errors="replace", low_memory=False)
        out = pd.DataFrame({"urn": d[urncol].map(current_urn)})
        for y in range(7, 12):
            cols = [c for c in d.columns if c.lower().replace("-", " ").endswith(f"year group {y}") and "time" in c.lower()]
            assert len(cols) == 4, (path, y, cols)  # full/part-time by sex
            out[y] = sum(num(d[c]).fillna(0) for c in cols)
        return out.groupby("urn").sum()
    g22, g25 = year_groups(c22f, "URN"), year_groups(c25f, "urn")
    ex = pd.read_csv(exf, dtype=str, encoding="utf-8-sig")
    EXY = ["202223", "202324", "202425"]
    ex = ex[ex.time_period.isin(EXY) & (ex.education_phase == "State-funded secondary")].copy()
    ex["urn"] = ex.school_urn.map(current_urn)
    for c in ["headcount", "perm_excl", "one_plus_susp"]:
        ex[c] = num(ex[c])
    exg = ex.groupby("urn").agg(head=("headcount", "sum"), pe=("perm_excl", "sum"), op=("one_plus_susp", "sum"), yrs=("time_period", "nunique"))
    y11_26, y10_26 = yg.get("Year group 11"), yg.get("Year group 10")
    for s in schools:
        u = s["urn"]
        if s.get("low") is None or s["low"] > 11:
            continue
        # the 2026 GCSE year group: Year 7 in January 2022, Year 10 in January 2025, Year 11 in January 2026
        a7 = g22[7].get(u); a10 = g25[10].get(u); a11 = y11_26.get(u) if y11_26 is not None else None
        if a7 and a7 >= 30 and a11 and a11 > 0:
            s["st_y7"], s["st_y11"] = int(a7), int(a11)
            s["st_ch"] = r1(100 * (a11 / a7 - 1), 1)
            if a10 and a10 > 0:
                s["st_y10"] = int(a10)
        # the 2025 GCSE year group: Year 8 in January 2022, Year 11 in January 2025
        b8, b11 = g22[8].get(u), g25[11].get(u)
        if b8 and b8 >= 30 and b11 and b11 > 0:
            s["st_prev"] = r1(100 * (b11 / b8 - 1), 1)
        if u in exg.index and exg.at[u, "head"] > 0 and exg.at[u, "yrs"] >= 2:
            e_ = exg.loc[u]
            s["ex_pe"] = int(e_.pe)                      # permanent exclusions over the years covered
            s["ex_yrs"] = int(e_.yrs)
            s["ex_pe_rate"] = r1(100 * e_.pe / e_["head"], 2)  # per 100 pupils per year
            s["ex_susp"] = r1(100 * e_.op / e_["head"], 1)     # % of pupils suspended at least once in a year
    sd = pd.DataFrame([{k: s.get(k) for k in ["va", "st_ch", "ex_pe_rate", "ex_susp"]} for s in schools if s.get("low") is not None and s["low"] <= 11])
    top = sd[sd.va >= sd.va.quantile(0.95)]
    stay_meta = {
        "n": int(sd.st_ch.notna().sum()),
        "median_change": r1(float(sd.st_ch.median()), 1), "p10_change": r1(float(sd.st_ch.quantile(0.1)), 1),
        "median_pe_rate": r1(float(sd.ex_pe_rate.median()), 2), "median_susp": r1(float(sd.ex_susp.median()), 1),
        "top5_change": r1(float(top.st_ch.median()), 1), "top5_pe_rate": r1(float(top.ex_pe_rate.median()), 2), "top5_susp": r1(float(top.ex_susp.median()), 1),
        "r_va_change": r1(float(sd.va.corr(sd.st_ch)), 2), "r_va_pe": r1(float(sd.va.corr(sd.ex_pe_rate)), 2), "r_va_susp": r1(float(sd.va.corr(sd.ex_susp)), 2),
        "exclusion_years": "2022/23 to 2024/25",
    }
    print("who stays:", stay_meta)

# private schools with A-level results: shown as an unranked layer
private = []
pg = gi[(gi["EstablishmentTypeGroup (name)"] == "Independent schools") & (num(gi.Easting) > 0) & gi.index.isin(k5last.index)]
plat, plon = osgb_to_wgs84(num(pg.Easting).values, num(pg.Northing).values)
for (u, g_), la_, lo_ in zip(pg.iterrows(), plat, plon):
    a = alevel(u)
    if not a.get("al_n") or a["al_n"] < 20:
        continue
    low, high = num(pd.Series([g_["StatutoryLowAge"], g_["StatutoryHighAge"]]))
    # GIAS calls a boys' school "Mixed" if its nursery or sixth form takes a few girls: go by the roll
    nb, ng = num(pd.Series([g_.get("NumberOfBoys"), g_.get("NumberOfGirls")])).fillna(0)
    sex = sexpol.get(u) if sexpol.get(u) in ("Mixed", "Boys", "Girls") else g_.get("Gender (name)")
    if nb + ng > 0 and max(nb, ng) / (nb + ng) >= 0.9:
        sex = "Boys" if nb > ng else "Girls"
    s = {
        "urn": u, "priv": True, "name": g_["EstablishmentName"], "la": g_.get("LA (name)"),
        "district": g_.get("DistrictAdministrative (name)"), "region": g_.get("GOR (name)"),
        "town": town(g_.get("Town")), "pc": clean(g_.get("Postcode")),
        "lat": round(float(la_), 5), "lon": round(float(lo_), 5),
        "sex": sex,
        "faith": clean(g_.get("ReligiousCharacter (name)")),
        "low": r1(low, 0), "high": r1(high, 0), "sixth": True,
        "boarders": clean(g_.get("Boarders (name)")) not in (None, "No boarders"),
        "web": clean(g_.get("SchoolWebsite")), "roll": r1(num(pd.Series([g_.get("NumberOfPupils")]))[0], 0),
    }
    s.update(a)
    private.append({k: v for k, v in s.items() if v is not None and not (isinstance(v, float) and math.isnan(v))})
with open(OUT / "private.json", "w") as f:
    f.write("[\n" + ",\n".join(json.dumps(x, separators=(",", ":"), allow_nan=False) for x in private) + "\n]\n")

df = pd.DataFrame(schools)
elig = df[(df.low <= 11) & (df.get("va").notna())]
nat = {
    "a8_26": r1(np.average(latest.a8, weights=latest.n)),
    "em5_26": r1(np.average(latest.em5.fillna(0), weights=latest.n)),
    "mixed_median": r1(census.mixed.median()),
    "mixed_p90": r1(census.mixed.quantile(0.9)),
}
# how A-level value added behaves: typical uncertainty, stability, and its link to the GCSE measure
_ci = (k5last.value_added_upper_ci - k5last.value_added_lower_ci) / 2
_pair = pd.DataFrame([(x.get("va"), x.get("al_va")) for x in schools if x.get("low") is not None and x["low"] <= 11]).dropna()
alevel_meta = {
    "ci_half_median": r1(float(_ci.median()), 2),
    "year_to_year_r": r1(float(k5va[K5Y[0]].corr(k5va[K5Y[1]])), 2),
    "r_with_adjusted_progress": r1(float(_pair[0].corr(_pair[1])), 2),
}
print("A-level VA:", alevel_meta)

meta = {
    "alevel": alevel_meta,
    "catchment": adm_meta,
    "built": pd.Timestamp.now().strftime("%Y-%m-%d"),
    "n_schools": len(schools),
    "national": nat,
    "models": models,
    "validation": validation,
    "weights": W,
    "stay": stay_meta,
    "n_private": len(private),
    "sources": {
        "ks4": "DfE Key stage 4 performance, 2025/26 provisional (published 15 Oct 2026); 2024/25 and 2023/24 final",
        "census": "DfE Schools, pupils and their characteristics, January 2026 census",
        "ofsted": "Ofsted state-funded schools management information, as at 30 November 2026 (and 31 August 2024 for older overall grades)",
        "gias": "DfE Get Information about Schools, 13 December 2026",
        "admissions": "DfE Secondary and primary school applications and offers, 2026 entry (first preferences and offers by school); last distances offered published by Greenwich, Haringey, Leeds and Lewisham councils",
        "stay": "DfE Schools, pupils and their characteristics, school-level data for January 2022, 2025 and 2026; DfE Suspensions and permanent exclusions in England, school level, 2022/23 to 2024/25",
        "ks5": "DfE 16 to 19 performance, school-level A-level results and value added, 2023/24 and 2024/25",
        "fft": "FFT Education Datalab, Contextualising Progress 8 annex (2023 results)",
        "area": "ONS Census 2021 table TS021; Electoral Commission 2016 EU referendum results",
    },
}
json.dump(meta, open(OUT / "meta.json", "w"), indent=1, allow_nan=False)
with open(OUT / "schools.json", "w") as f:  # one array, one school per line
    f.write("[\n" + ",\n".join(json.dumps(x, separators=(",", ":"), allow_nan=False) for x in schools) + "\n]\n")
if "cp" in df:  # published last distance offered, flattened for the CSV
    for k_, c_ in [("km", "pub_km"), ("hi", "pub_km_max"), ("y", "pub_year")]:
        df[c_] = [x.get(k_) if isinstance(x, dict) else None for x in df.cp]
flat = df.drop(columns=[c for c in ["eth", "mix", "ethd", "of_grades", "p8ci_24", "of_ungraded", "al_vay", "ad_q", "al_ci", "cp", "p8g_24"] if c in df])
flat.to_csv(OUT / "schools.csv", index=False)

# boundaries: just what the map needs
lads = json.load(open(RAW / "geo" / "lad24_buc.geojson"))
for f in lads["features"]:
    f["properties"] = {"n": f["properties"]["LAD24NM"]}
    f.pop("id", None)
json.dump(lads, open(OUT / "lads.json", "w"), separators=(",", ":"))

print("private schools with A levels", len(private), "| state schools with A-level VA", int(df.al_va.notna().sum()))
print("schools", len(schools), "| with value-added", int(df.va.notna().sum()), "| eligible for Y7 entry", len(elig))
print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "coef"} for k, v in models.items()}, indent=1))
print(json.dumps(validation, indent=1))
print("remain matched LADs", len(remain), "of", len(lad_name))
