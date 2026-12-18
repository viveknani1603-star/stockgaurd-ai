import pathlib, sys
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ai_engine.risk_engine import score_series


def series(sales, on_hand=None, promo=None, receipts=None):
    n = len(sales)
    return pd.DataFrame({"date": pd.date_range("2026-10-01", periods=n), "sales": sales,
                         "on_hand": on_hand if on_hand is not None else [20] * n, "receipts": receipts or [0] * n,
                         "promo": promo or [0] * n, "festival": [0] * n})


def test_fast_mover_quiet_with_stock_is_flagged():
    r = score_series(series([10] * 50 + [0] * 5), "active", 100)
    assert r["prediction"] == "PHANTOM" and r["risk_score"] >= 70 and r["zero_run_days"] == 5 and r["reasons"]


def test_normal_sales_not_flagged():
    r = score_series(series([10] * 55), "active", 100)
    assert r["prediction"] == "NORMAL" and r["risk_score"] < 40


def test_slow_mover_is_capped():
    s = [0] * 7 + [1] + [0] * 6 + [1] + [0] * 40
    r = score_series(series(s), "active", 400)
    assert r["prediction"] == "NORMAL" and r["risk_score"] <= 35


def test_delisted_is_decoy():
    r = score_series(series([5] * 40 + [0] * 10), "delisted", 50)
    assert r["prediction"] == "DELISTED" and r["risk_score"] < 40


def test_zero_stock_is_not_phantom():
    r = score_series(series([10] * 50 + [0] * 5, on_hand=[20] * 50 + [0] * 5), "active", 100)
    assert r["prediction"] == "NORMAL"


def test_promotion_makes_silence_more_unusual():
    base = [4] * 40 + [0] * 3
    plain = score_series(series(base), "active", 100)["risk_score"]
    promo = score_series(series(base, promo=[0] * 40 + [1] * 3), "active", 100)["risk_score"]
    assert promo >= plain


def test_misplaced_after_delivery():
    s = [3] * 45 + [0] * 5
    oh = [30] * 44 + [2] + [26] * 5
    r = score_series(series(s, on_hand=oh, receipts=[0] * 45 + [24, 0, 0, 0, 0]), "active", 100)
    assert r["prediction"] == "MISPLACED"


def test_missing_sales_do_not_count_as_zero():
    r = score_series(series([10] * 50 + [np.nan] * 3), "active", 100)
    assert r["zero_run_days"] == 0
