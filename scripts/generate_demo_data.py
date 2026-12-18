"""Generate clearly-labelled SYNTHETIC demo data (not official competition data).
Run:  python scripts/generate_demo_data.py
"""
import math, pathlib
import numpy as np, pandas as pd

OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "demo"
AS_OF = pd.Timestamp("2026-12-17")
DAYS = 90
rng = np.random.default_rng(26)
dates = pd.date_range(AS_OF - pd.Timedelta(days=DAYS - 1), AS_OF)
FEST = (dates >= "2026-10-28") & (dates <= "2026-11-09")  # festival window (demo)

STORES = [("S01", "Banjara Hills", 1.3), ("S02", "Gachibowli", 1.2), ("S03", "Kukatpally", 1.1),
          ("S04", "Secunderabad", 1.0), ("S05", "Madhapur", 1.0), ("S06", "Dilsukhnagar", 0.9),
          ("S07", "Uppal", 0.9), ("S08", "Begumpet", 0.8)]
# sku, name, category, price(INR), base units/day, status, festival_sku
PRODUCTS = [
 ("P001","Toor Dal 1 kg","Staples",165,9,"active",0),("P002","Basmati Rice 5 kg","Staples",640,6,"active",0),
 ("P003","Whole Wheat Atta 5 kg","Staples",285,8,"active",0),("P004","Sunflower Oil 1 L","Staples",145,7,"active",0),
 ("P005","Sugar 1 kg","Staples",52,10,"active",0),("P006","Full Cream Milk 1 L","Dairy",68,14,"active",0),
 ("P007","Curd 400 g","Dairy",40,8,"active",0),("P008","Salted Butter 100 g","Dairy",58,5,"active",0),
 ("P009","Masala Chips 90 g","Snacks",30,12,"active",0),("P010","Marie Biscuits 250 g","Snacks",35,9,"active",0),
 ("P011","Cola 2 L","Beverages",95,8,"active",0),("P012","Mango Juice 1 L","Beverages",110,5,"active",0),
 ("P013","Filter Coffee 200 g","Beverages",260,3.5,"active",0),("P014","Green Tea 25 bags","Beverages",180,2.5,"active",0),
 ("P015","Dish Wash Liquid 500 ml","Household",120,4,"active",0),("P016","Laundry Detergent 2 kg","Household",390,3.5,"active",0),
 ("P017","Bath Soap 4-pack","Personal Care",190,4.5,"active",0),("P018","Shampoo 340 ml","Personal Care",280,3,"active",0),
 ("P019","Diya Set 12 pcs","Festival",150,1.0,"active",1),("P020","Festival Sweet Box 500 g","Festival",450,1.2,"active",1),
 ("P021","Saffron Premium 1 g","Premium",420,0.15,"active",0),("P022","Almond Butter 340 g","Premium",520,1.6,"active",0),
 ("P023","Classic Cream Biscuits 300 g","Snacks",45,6,"delisted",0),("P024","Instant Noodles 4-pack","Snacks",60,7,"active",0),
]
WD = {0:1.0,1:0.95,2:0.95,3:1.0,4:1.15,5:1.3,6:1.3}
# Scenario injections: (store, sku) -> dict
PHANTOM = {("S01","P001"):6, ("S03","P011"):3, ("S01","P002"):4, ("S02","P006"):3, ("S03","P009"):5,
           ("S05","P004"):3, ("S06","P003"):5, ("S02","P017"):7, ("S04","P010"):4, ("S08","P012"):3,
           ("S05","P024"):4, ("S03","P016"):6}
PROMO_LAST10 = {("S03","P011")}
MISPLACED = {("S05","P022"):5}
ADJUST = {("S08","P004"):(4, 48)}   # (quiet days, unexplained units added)
SLOW_QUIET = {("S04","P021"):8}
STALE_STORE, STALE_DAYS = "S07", 5
DELIST_IDX = DAYS - 35

promo_cal = {p[0]: (lambda s: [(s, s + 6), (s + 40 if s < 40 else s - 30, (s + 46 if s < 40 else s - 24))])(int(rng.integers(5, 35))) for p in PRODUCTS}

rows = []
for sid, _, sf in STORES:
    for sku, _, _, _, base, status, fsku in PRODUCTS:
        cap = max(12, math.ceil(base * sf * 10))
        key = (sid, sku)
        oh = cap
        promo = np.zeros(DAYS, int)
        for a, b in promo_cal[sku]:
            promo[a:b + 1] = 1
        if key in PROMO_LAST10:
            promo[-10:] = 1
        frozen_from = DAYS - PHANTOM[key] if key in PHANTOM else None
        for t in range(DAYS):
            lam = base * sf * WD[dates[t].dayofweek] * (1.7 if promo[t] else 1) * (8 if (fsku and FEST[t]) else 1)
            s = int(rng.poisson(lam)); rec = 0; miss = False
            quiet = False
            if frozen_from is not None and t >= frozen_from: quiet = True
            if key in MISPLACED and t >= DAYS - MISPLACED[key]: quiet = True
            if key in ADJUST and t >= DAYS - ADJUST[key][0]: quiet = True
            if key in SLOW_QUIET and t >= DAYS - SLOW_QUIET[key]: quiet = True
            if status == "delisted" and t >= DELIST_IDX: quiet = True
            if sid == STALE_STORE and t >= DAYS - STALE_DAYS: miss = True
            if quiet: s = 0
            if miss:
                rows.append((sid, sku, dates[t], np.nan, oh, 0, promo[t], int(FEST[t]))); continue
            s = min(s, oh)
            frozen = quiet and key not in SLOW_QUIET or (quiet and status == "delisted")
            if not frozen:
                oh -= s
                if status == "delisted" and t < DELIST_IDX: pass
            if frozen_from is not None and t == frozen_from - 1 and oh < 20:
                rec = 20 - oh; oh = 20            # make sure the system shows stock before it goes quiet
            if key in MISPLACED:
                n = MISPLACED[key]
                if t == DAYS - n - 1: s += max(0, oh - 3); oh = min(oh, 3)
                if t == DAYS - n: rec = 24; oh += 24
            if key in ADJUST and t == DAYS - ADJUST[key][0]: oh += ADJUST[key][1]   # no receipt recorded
            if status == "delisted" and t == DELIST_IDX: oh = int(rng.integers(5, 14))
            if status == "active" and not quiet and oh <= cap * 0.25 and (key not in MISPLACED or t < DAYS - MISPLACED[key] - 1):
                rec = cap - oh; oh = cap
            rows.append((sid, sku, dates[t], s, oh, rec, promo[t], int(FEST[t])))

daily = pd.DataFrame(rows, columns=["store_id","sku","date","sales","on_hand","receipts","promo","festival"])
OUT.mkdir(parents=True, exist_ok=True)
daily.to_csv(OUT / "daily.csv", index=False)
pd.DataFrame([(a, b, "Hyderabad", c) for a, b, c in STORES], columns=["store_id","name","city","size_factor"]).to_csv(OUT / "stores.csv", index=False)
pd.DataFrame([p[:6] for p in PRODUCTS], columns=["sku","name","category","price","base_units_per_day","status"]).drop(columns="base_units_per_day").to_csv(OUT / "products.csv", index=False)

SC = [
 ("SC1","High-demand staple goes silent","S01","P001","Toor Dal normally sells about 12 units a day here. For 6 days no sales were recorded, yet the system still shows 20 units.","Positive recorded stock; 6 straight days with zero sales; stock count unchanged; strong history of daily sales.","Flagged as PHANTOM with a very high score because 6 quiet days is extremely unlikely for this product.","Walk to aisle, check the Toor Dal shelf and backroom, then record the result."),
 ("SC2","Festival lull after Diwali","S02","P019","Diya Sets sold in bulk during the festival window, then sales fell back. Zero sales now is normal.","Festival days are excluded from the baseline; normal demand is low.","Ignored (NORMAL). Quiet days are expected once the festival is over.","No visit needed. Keep monitoring."),
 ("SC3","Promotion with sudden silence","S03","P011","Cola 2 L was on promotion for 10 days. Sales stopped for the last 3 days while stock stays positive.","Promotion active (higher expected demand); 3 quiet days; stock unchanged.","Flagged as PHANTOM. The promotion raises expected demand, so silence is even more unusual.","Check the promo display and shelf first, then the backroom."),
 ("SC4","Slow mover with natural zeros","S04","P021","Saffron Premium sells about once every 6 days. Eight days with no sales is normal for it.","Very low baseline demand; quiet days are common.","Ignored (NORMAL / low risk). Alerting here would waste an inspection.","No visit needed."),
 ("SC5","Delivery received but not on shelf","S05","P022","Almond Butter stock arrived 5 days ago after running low, but nothing has sold since.","Receipt recorded; zero sales since delivery; earlier stock was low.","Flagged as MISPLACED (a hypothesis): stock may be in the backroom or another aisle.","Check backroom and nearby aisles before marking the shelf empty."),
 ("SC6","Delisted product","ALL","P023","Classic Cream Biscuits were discontinued. The system still shows leftover units and sales are zero.","Product status is delisted.","Labelled DELISTED and not counted as a detection. An empty shelf is intentional.","No visit needed. Ask head office to clear stock records."),
 ("SC7","Store feed failure","S07","P001","The Uppal store stopped sending sales for 5 days. Stock numbers are frozen for every product.","Missing sales for most products at one store; stock not changing.","Labelled DATA_ISSUE. The system will not guess about shelves when the feed is broken.","Raise an IT ticket for the store feed. Re-run after it is fixed."),
 ("SC8","Unusual inventory adjustment","S08","P004","Sunflower Oil stock rose by 48 units with no delivery recorded, and no sales followed.","Positive adjustment without a receipt; 4 quiet days.","Flagged as PHANTOM with an adjustment note: the recorded stock may be wrong.","Count the shelf and backroom and ask who made the adjustment."),
]
pd.DataFrame(SC, columns=["scenario_id","title","store_id","sku","what_happened","signals","system_decision","employee_action"]).to_csv(OUT / "scenarios.csv", index=False)
print("Demo data written to", OUT, "rows:", len(daily))
