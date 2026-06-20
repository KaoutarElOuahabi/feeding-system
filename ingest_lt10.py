"""
LT10 -> stock ingestion for the Feeding System.

Keep exporting LT10 to Excel exactly as you do today. This script loads that
file into the shared database so every user sees the same stock.

Schedule it with Windows Task Scheduler (e.g. every 2 hours):
    python C:\\feeding\\ingest_lt10.py

Requirements:
    pip install pandas sqlalchemy psycopg2-binary openpyxl
"""

import sys
from datetime import datetime

import pandas as pd
from sqlalchemy import create_engine, text

# ---------------------------------------------------------------------------
# CONFIG  -- edit to match your environment
# ---------------------------------------------------------------------------
DB_URL = "postgresql+psycopg2://feeding_user:CHANGE_ME@localhost:5432/feeding"

LT10_FILE  = r"C:\SAP_Exports\LT10.xlsx"   # path to the LT10 export
LT10_SHEET = 0                              # sheet name or index

# Map the headers in YOUR LT10 export to the stock fields.
# Change the right-hand strings to the exact column names in your file.
COLS = {
    "material_code": "Material",          # material number
    "storage_type":  "Typ",               # storage type (Lagertyp): 211, 981...
    "storage_bin":   "Storage Bin",       # bin (Lagerplatz)
    "quantity":      "Available stock",   # available quantity
}

# If True, materials/bins not present in this export are set to 0
# (so stock that disappeared from SAP doesn't linger in the app).
ZERO_OUT_MISSING = True
# ---------------------------------------------------------------------------


def load_lt10(path, sheet):
    # dtype=str on SAP code columns prevents numeric coercion corruption.
    dtype_map = {COLS["material_code"]: str}
    if "hu" in COLS:
        dtype_map[COLS["hu"]] = str
    if "batch" in COLS:
        dtype_map[COLS["batch"]] = str
    df = pd.read_excel(path, sheet_name=sheet, dtype=dtype_map)
    df = df.rename(columns={v: k for k, v in COLS.items()})
    df = df[list(COLS.keys())].copy()

    def _clean_sap_code(value, hu_width=None):
        if pd.isna(value):
            return ""
        text_value = str(value).strip()
        if text_value.lower() == "nan":
            return ""
        if text_value.endswith(".0"):
            maybe_int = text_value[:-2]
            if maybe_int.isdigit():
                text_value = maybe_int
        if hu_width is not None and text_value.isdigit() and len(text_value) < hu_width:
            text_value = text_value.zfill(hu_width)
        return text_value

    df["material_code"] = df["material_code"].apply(_clean_sap_code)
    df["storage_type"]  = df["storage_type"].astype(str).str.strip()
    df["storage_bin"]   = df["storage_bin"].astype(str).str.strip()
    df["quantity"]      = pd.to_numeric(df["quantity"], errors="coerce").fillna(0)

    df = df[(df["material_code"] != "") & (df["material_code"].str.lower() != "nan")]

    # one row per (material, storage_type, bin)
    df = (df.groupby(["material_code", "storage_type", "storage_bin"],
                     as_index=False)["quantity"].sum())
    return df


def upsert_stock(engine, df):
    now = datetime.now()
    with engine.begin() as conn:
        if ZERO_OUT_MISSING:
            conn.execute(text("UPDATE stock SET quantity = 0, last_updated = :ts"),
                         {"ts": now})

        for mc in df["material_code"].unique():
            conn.execute(text("""
                INSERT INTO materials (material_code) VALUES (:mc)
                ON CONFLICT (material_code) DO NOTHING
            """), {"mc": mc})

        for row in df.itertuples(index=False):
            conn.execute(text("""
                INSERT INTO stock (material_code, storage_type, storage_bin,
                                   quantity, last_updated)
                VALUES (:m, :t, :b, :q, :ts)
                ON CONFLICT (material_code, storage_type, storage_bin)
                DO UPDATE SET quantity = EXCLUDED.quantity,
                              last_updated = EXCLUDED.last_updated
            """), {"m": row.material_code, "t": row.storage_type,
                   "b": row.storage_bin, "q": float(row.quantity), "ts": now})
    return len(df)


def log_import(engine, source, rows, status, message):
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO stock_import_log (source_file, rows_loaded, status, message)
            VALUES (:s, :r, :st, :m)
        """), {"s": source, "r": rows, "st": status, "m": message})


def main():
    engine = create_engine(DB_URL)
    try:
        df = load_lt10(LT10_FILE, LT10_SHEET)
        if df.empty:
            log_import(engine, LT10_FILE, 0, "FAILED", "No valid rows in export")
            print("No valid rows found - aborting.")
            sys.exit(1)
        rows = upsert_stock(engine, df)
        log_import(engine, LT10_FILE, rows, "OK", "Stock updated")
        print(f"OK - {rows} stock rows updated at {datetime.now():%Y-%m-%d %H:%M}")
    except Exception as exc:
        log_import(engine, LT10_FILE, 0, "FAILED", str(exc))
        print(f"FAILED - {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
