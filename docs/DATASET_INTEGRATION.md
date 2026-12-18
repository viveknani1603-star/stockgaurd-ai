# Using the official dataset
1. Put the files in `data/official/`. The loader reads `stores`, `products`, `daily` as .csv or .parquet.
2. Our required columns: stores(store_id,name) products(sku,name,category,price,status) daily(store_id,sku,date,sales,on_hand). Optional daily columns: receipts, promo, festival (filled with 0 if absent).
3. If official names differ, create `data/official/column_map.json`:
   `{"daily": {"qty_sold": "sales", "stock_on_hand": "on_hand", "store": "store_id"}, "products": {"item_id": "sku"}}`
4. Set `DATA_SOURCE=official` in `.env`, restart. The UI badge changes from DEMO DATA to OFFICIAL DATA. The Data and Model page shows the quality report.
5. `status` must contain the word `delisted` for discontinued products. Map the official lifecycle column to it if there is one.
The official download source was not verified from this environment. Use the files given by the organisers.
