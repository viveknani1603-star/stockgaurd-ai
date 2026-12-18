"""Explainable baseline risk engine for phantom stock-outs.

Idea: if a product normally sells U units/day and the system shows stock, then a run of
zero-sales days is unlikely. We measure how unlikely using a Poisson model and turn that
into a 0-100 score. Every number shown to the user is computed from the data.
This is a statistical baseline, NOT a trained ML model, and its accuracy is not measured.
A trained model can replace score_series() later without changing the API.
"""
import math
from dataclasses import dataclass
import numpy as np
import pandas as pd


@dataclass
class Config:
    high: float = 70.0
    medium: float = 40.0
    baseline_days: int = 60
    k: float = 3.5               # score = 100 * (1 - exp(-surprise / k))
    default_promo_uplift: float = 1.5
    default_festival_uplift: float = 3.0
    stale_days: int = 4
    min_daily_units: float = 0.5   # below this, quiet days carry little information
    slow_cap: float = 35.0


CFG = Config()


def _base(**kw):
    r = dict(prediction="NORMAL", risk_score=0.0, confidence=0.0, confidence_label="Low", zero_run_days=0,
             baseline_daily_units=0.0, expected_units_in_run=0.0, daily_revenue_at_risk=0.0, reasons=[])
    r.update(kw)
    return r


def conf_label(c):
    return "High" if c >= 0.75 else "Medium" if c >= 0.45 else "Low"


def store_feed_stale(store_df: pd.DataFrame, cfg: Config = CFG) -> bool:
    """True when most products at a store have no sales values in the last few days."""
    last = sorted(store_df["date"].unique())[-cfg.stale_days:]
    recent = store_df[store_df["date"].isin(last)]
    return bool(len(recent) and recent["sales"].isna().mean() >= 0.8)


def _odds(p):
    if p >= 0.5:
        return "not unusual"
    n = 1 / max(p, 1e-12)
    return "less than 1 in 1,000,000" if n > 1e6 else f"about 1 in {int(round(n)):,}"


def score_series(df: pd.DataFrame, status: str, price: float, feed_stale: bool = False, cfg: Config = CFG) -> dict:
    df = df.sort_values("date").reset_index(drop=True)
    if status == "delisted":
        return _base(prediction="DELISTED", risk_score=5, confidence=0.9, confidence_label="High",
                     reasons=["This product is delisted, so an empty shelf is expected. It is treated as a decoy, not a detection."])
    if feed_stale:
        n = int(df["sales"].iloc[-cfg.stale_days:].isna().sum())
        return _base(prediction="DATA_ISSUE", confidence=0.2, confidence_label="Low",
                     reasons=[f"The store's data feed looks broken: {n} of the last {cfg.stale_days} days have no sales values and stock is not changing.",
                              "Shelf risk cannot be judged until the feed is fixed."])
    sales, oh, rec = df["sales"], df["on_hand"], df["receipts"]
    run = 0
    for v in sales.iloc[::-1]:
        if v == 0:
            run += 1
        else:
            break
    hist = (df.iloc[: len(df) - run] if run else df).tail(cfg.baseline_days)
    clean = hist[(hist.promo == 0) & (hist.festival == 0) & hist.sales.notna()]
    lam = float(clean.sales.mean()) if len(clean) else 0.0
    n_hist = len(clean)
    reasons, out_extra = [], {}
    wf = {}
    if lam > 0:
        g = clean.groupby(clean["date"].dt.dayofweek)["sales"].agg(["mean", "count"])
        wf = {d: (r["mean"] * r["count"] + lam * 3) / (r["count"] + 3) / lam for d, r in g.iterrows()}
    ph = hist[(hist.promo == 1) & hist.sales.notna()]
    p_up = float(np.clip(ph.sales.mean() / lam, 1, 3)) if len(ph) >= 3 and lam > 0 else cfg.default_promo_uplift
    fh = hist[(hist.festival == 1) & hist.sales.notna()]
    f_up = float(np.clip(fh.sales.mean() / lam, 1, 8)) if len(fh) >= 3 and lam > 0 else cfg.default_festival_uplift
    window = df.iloc[len(df) - run:] if run else df.iloc[0:0]
    expected = 0.0
    for _, r in window.iterrows():
        expected += lam * wf.get(r["date"].dayofweek, 1.0) * (p_up if r["promo"] else 1) * (f_up if r["festival"] else 1)
    surprise = expected / math.log(10)                        # -log10 P(all quiet days by chance)
    p_quiet = math.exp(-expected)
    stock_frac = float((window["on_hand"] > 0).mean()) if run else 0.0
    score = 100 * (1 - math.exp(-surprise / cfg.k)) * stock_frac
    frozen = run >= 3 and window["on_hand"].nunique() == 1 and stock_frac > 0
    adj_day = None
    if run >= 2:
        d = oh.diff()
        idx = [i for i in range(max(1, len(df) - run - 1), len(df)) if d.iloc[i] > max(10, 4 * lam) and rec.iloc[i] == 0]
        if idx:
            adj_day = idx[0]
    mis_day = None
    if run >= 2:
        for i in range(len(df) - run, len(df)):
            if rec.iloc[i] > 0 and i > 0 and oh.iloc[i - 1] <= 3 * max(lam, 1):
                mis_day = i
                break
    if score >= 20 and frozen:
        score += 8
    if score >= 20 and adj_day is not None:
        score += 12
    score = float(min(100, score))
    slow = lam < cfg.min_daily_units
    if slow:
        score = min(score, cfg.slow_cap)
    pred = "NORMAL" if score < cfg.medium else ("MISPLACED" if mis_day is not None else "PHANTOM")
    if run >= 1 and stock_frac > 0:
        reasons.append(f"Recorded stock stayed above zero on {int((window['on_hand'] > 0).sum())} of {run} days while no sales were recorded.")
    if lam > 0 and run >= 1:
        reasons.append(f"This product usually sells about {lam:.1f} units a day here. {run} quiet days in a row is {_odds(p_quiet)} by chance.")
    if run and window["promo"].any() and lam > 0:
        reasons.append(f"A promotion was active, so expected demand was raised {p_up:.1f}x. That makes the quiet period more unusual.")
    if run and window["festival"].any() and lam > 0:
        reasons.append(f"Festival-season days were counted at {f_up:.1f}x normal demand.")
    if frozen:
        reasons.append("Recorded stock has not changed at all during the quiet period.")
    if adj_day is not None:
        reasons.append(f"Stock rose by {int(oh.iloc[adj_day] - oh.iloc[adj_day - 1])} units on {df['date'].iloc[adj_day].date()} with no matching delivery recorded.")
    if mis_day is not None and pred == "MISPLACED":
        reasons.append(f"{int(rec.iloc[mis_day])} units were received on {df['date'].iloc[mis_day].date()} after stock was low, but nothing has sold since. The stock may be in the backroom or another aisle (a hypothesis, not confirmed).")
    if slow and run:
        reasons.append(f"Sales are normally rare for this product (about {lam:.2f} units a day), so quiet days say little. Score is capped.")
    elif pred == "NORMAL":
        reasons.append("Recent sales are consistent with normal variation for this product.")
    nan_recent = float(sales.tail(14).isna().mean())
    conf = min(1, n_hist / 40) * min(1, lam * n_hist / 30) * (0.6 if nan_recent > 0.15 else 1.0)
    per_day = expected / run if run else 0.0
    return _base(prediction=pred, risk_score=round(score, 1), confidence=round(conf, 2), confidence_label=conf_label(conf),
                 zero_run_days=run, baseline_daily_units=round(lam, 2), expected_units_in_run=round(expected, 1),
                 daily_revenue_at_risk=round(per_day * price, 0) if pred in ("PHANTOM", "MISPLACED") else 0.0,
                 reasons=reasons, promo_uplift=round(p_up, 2))


def run_engine(data, cfg: Config = CFG) -> list:
    """Score every store/SKU pair. Returns a list of dicts sorted by risk (highest first)."""
    prod = data.products.set_index("sku")
    stale = {sid: store_feed_stale(g, cfg) for sid, g in data.daily.groupby("store_id")}
    names = data.stores.set_index("store_id")["name"].to_dict()
    out = []
    for (sid, sku), g in data.daily.groupby(["store_id", "sku"]):
        if sku not in prod.index:
            continue
        p = prod.loc[sku]
        r = score_series(g, str(p["status"]), float(p["price"]), stale.get(sid, False), cfg)
        r.update(store_id=sid, store_name=names.get(sid, sid), sku=sku, product_name=p["name"],
                 product_category=p["category"], price=float(p["price"]))
        out.append(r)
    out.sort(key=lambda r: (-r["risk_score"], -r["daily_revenue_at_risk"]))
    return out
