"""Load, validate and clean data. Works for demo data and (later) official data.
Folder layout:  data/<source>/stores.csv, products.csv, daily.csv  (CSV or .parquet)
Optional data/<source>/column_map.json maps official column names to ours, e.g.
  {"daily": {"qty_sold": "sales", "stock_on_hand": "on_hand", "store": "store_id"}}
"""
import json, pathlib
from dataclasses import dataclass, field
import pandas as pd

REQUIRED = {
    "stores": ["store_id", "name"],
    "products": ["sku", "name", "category", "price", "status"],
    "daily": ["store_id", "sku", "date", "sales", "on_hand"],
}
OPTIONAL_DEFAULTS = {"daily": {"receipts": 0, "promo": 0, "festival": 0}}


@dataclass
class Data:
    source: str
    stores: pd.DataFrame
    products: pd.DataFrame
    daily: pd.DataFrame
    scenarios: pd.DataFrame
    quality: dict = field(default_factory=dict)
    as_of: str = ""


class DataError(Exception):
    pass


def _read(folder: pathlib.Path, name: str):
    for ext, fn in ((".csv", pd.read_csv), (".parquet", pd.read_parquet)):
        p = folder / (name + ext)
        if p.exists():
            return fn(p)
    return None


def load_data(data_dir, source="demo") -> Data:
    folder = pathlib.Path(data_dir) / source
    if not folder.exists():
        raise DataError(f"Data folder not found: {folder}")
    cmap = {}
    if (folder / "column_map.json").exists():
        cmap = json.loads((folder / "column_map.json").read_text(encoding="utf-8"))
    frames, issues = {}, []
    for name, cols in REQUIRED.items():
        df = _read(folder, name)
        if df is None:
            raise DataError(f"Missing file {name}.csv (or .parquet) in {folder}")
        df = df.rename(columns=cmap.get(name, {}))
        missing = [c for c in cols if c not in df.columns]
        if missing:
            raise DataError(f"{name}: missing required columns {missing}. Add them to column_map.json.")
        for c, v in OPTIONAL_DEFAULTS.get(name, {}).items():
            if c not in df.columns:
                df[c] = v
                issues.append(f"{name}.{c} not provided; filled with {v}")
        frames[name] = df
    d, q = frames["daily"].copy(), {"issues": issues}
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    q["rows_total"] = int(len(d))
    q["bad_dates_dropped"] = int(d["date"].isna().sum())
    d = d.dropna(subset=["date"])
    q["duplicates_dropped"] = int(d.duplicated(["store_id", "sku", "date"]).sum())
    d = d.drop_duplicates(["store_id", "sku", "date"]).sort_values(["store_id", "sku", "date"])
    for c in ("sales", "on_hand", "receipts", "promo", "festival"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    q["missing_sales_values"] = int(d["sales"].isna().sum())          # kept as missing, never guessed
    q["missing_on_hand_values"] = int(d["on_hand"].isna().sum())
    d["on_hand"] = d.groupby(["store_id", "sku"])["on_hand"].ffill()   # carry last known stock forward
    q["negative_on_hand_clipped"] = int((d["on_hand"] < 0).sum())
    d["on_hand"] = d["on_hand"].clip(lower=0).fillna(0)
    q["negative_sales_clipped"] = int((d["sales"] < 0).sum())
    d["sales"] = d["sales"].clip(lower=0)
    d[["receipts", "promo", "festival"]] = d[["receipts", "promo", "festival"]].fillna(0)
    q["series_count"] = int(d.groupby(["store_id", "sku"]).ngroups)
    q["date_from"], q["date_to"] = str(d["date"].min().date()), str(d["date"].max().date())
    sc = _read(folder, "scenarios")
    if sc is None:
        sc = pd.DataFrame(columns=["scenario_id", "title", "store_id", "sku", "what_happened", "signals", "system_decision", "employee_action"])
    return Data(source, frames["stores"], frames["products"], d.reset_index(drop=True), sc, q, q["date_to"])
