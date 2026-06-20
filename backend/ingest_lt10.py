"""
LT10 Stock Importer
====================
Reads your LT10 Excel export and loads stock into the feeding system database.
Each row in LT10 = one box (HU) at one bin for one material.

Run whenever you export a fresh LT10 from SAP:
    python ingest_lt10.py

Run from the backend/ folder so it finds your .env file.
"""

import sys
import os
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# CONFIG — adjust if your LT10 export columns move
# ---------------------------------------------------------------------------
LT10_FILE  = r"C:\SAP_Exports\LT10.xlsx"   # change to your file path
LT10_SHEET = 0                               # first sheet

# The 7 LT10 columns we read (by header name): Material, Storage Type, Storage Bin,
# Storage Unit (HU), Available stock, Base Unit of Measure, Batch.

# Storage types to EXCLUDE (blocked, audit, quarantine, transit)
# 981 = Audit, 995/999 = blocked. Comment out any you want to include.
EXCLUDE_STORAGE_TYPES = {"981", "985", "986", "995", "999", "TMP"}
# ---------------------------------------------------------------------------


def load_env_db():
    for candidate in [Path(".env"), Path("../.env")]:
        if candidate.exists():
            load_dotenv(candidate)
            break
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL not found in .env")
    return url


def read_lt10(filepath):
    print(f"Reading: {filepath}")
    # Read all columns, use header row. Material AND Storage Unit (HU) must be
    # read as strings: both are barcodes/identifiers — a numeric HU read as a
    # float would gain a ".0" suffix and never match the physical scan.
    df = pd.read_excel(filepath, sheet_name=LT10_SHEET, header=0,
                   dtype={"Material": str, "Storage Unit": str, "Batch": str})

    # Extract only the 7 LT10 columns we use (ignore the rest).
    df = df[["Storage Bin", "Storage Type", "Material",
         "Available stock", "Base Unit of Measure",
         "Storage Unit", "Batch"]].copy()
    df.columns = ["storage_bin", "storage_type", "material_code",
                "quantity", "uom", "hu", "batch"]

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

    # Clean
    df["material_code"] = df["material_code"].apply(_clean_sap_code)
    df["storage_type"]  = df["storage_type"].astype(str).str.strip()
    df["storage_bin"]   = df["storage_bin"].astype(str).str.strip()
    # pandas keeps NaN through astype(str), so fill blanks first — hu is NOT NULL
    # in the DB and rows without a Storage Unit must collapse into the hu='' bucket.
    df["hu"]            = df["hu"].apply(lambda x: _clean_sap_code(x, hu_width=10))
    df["batch"]         = df["batch"].apply(_clean_sap_code)
    df["uom"]           = df["uom"].fillna("PC").astype(str).str.strip()
    df["quantity"]      = pd.to_numeric(df["quantity"], errors="coerce").fillna(0)

    # Remove rows with no material or zero/negative quantity
    df = df[df["material_code"].str.len() > 0]
    df = df[~df["material_code"].isin({"nan", "0", ""})]
    df = df[df["quantity"] > 0]

    # Exclude blocked/audit storage types
    df = df[~df["storage_type"].isin(EXCLUDE_STORAGE_TYPES)]

    print(f"  {len(df)} stock rows after cleaning "
          f"({df['material_code'].nunique()} materials, "
          f"{df['storage_type'].nunique()} storage types)")
    print(f"  Storage types included: {sorted(df['storage_type'].unique())}")
    print(f"  Rows with HU: {(df['hu'] != '').sum()}")
    return df


def upsert_stock(engine, df):
    now = datetime.utcnow()
    with engine.begin() as conn:
        # Ensure all materials exist in the materials table
        for mc in df["material_code"].unique():
            uom = df[df["material_code"] == mc]["uom"].iloc[0]
            exists = conn.execute(
                text("SELECT material_code FROM materials WHERE material_code=:mc"),
                {"mc": mc}
            ).first()
            if not exists:
                conn.execute(
                    text("INSERT INTO materials (material_code, uom) VALUES (:mc, :u)"),
                    {"mc": mc, "u": uom}
                )
            else:
                # Update UoM if it was missing
                conn.execute(
                    text("UPDATE materials SET uom=:u WHERE material_code=:mc AND (uom IS NULL OR uom='')"),
                    {"u": uom, "mc": mc}
                )

        # Zero out all existing stock (will be replaced by this import)
        conn.execute(text("UPDATE stock SET quantity=0, last_updated=:ts"), {"ts": now})

        # One row per HU box — key is (storage_type, storage_bin, material_code, hu,
        # batch). The warehouse scans an HU barcode to feed, so stock is tracked per
        # box; batch is kept in the key so two batches in one bin stay distinct for
        # FIFO. Identical lines are summed; boxes with no HU collapse into the hu=''
        # bucket per bin+batch.
        agg = (df.groupby(
                    ["storage_type", "storage_bin", "material_code", "hu", "batch"],
                    as_index=False, dropna=False)
                 ["quantity"].sum())

        inserted = 0
        for _, row in agg.iterrows():
            conn.execute(text("""
                INSERT INTO stock (material_code, storage_type, storage_bin, hu, batch, quantity, last_updated)
                VALUES (:m, :t, :b, :hu, :batch, :q, :ts)
                ON CONFLICT (storage_type, storage_bin, material_code, hu, batch)
                DO UPDATE SET quantity=EXCLUDED.quantity, last_updated=EXCLUDED.last_updated
            """), {
                "m": row["material_code"], "t": row["storage_type"],
                "b": row["storage_bin"],   "hu": row["hu"], "batch": row["batch"],
                "q": float(row["quantity"]), "ts": now
            })
            inserted += 1

    print(f"  {inserted} stock rows upserted (per HU box)")
    return inserted


def log_import(engine, source, rows, status, message):
    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO stock_import_log (source_file, rows_loaded, status, message) "
                     "VALUES (:s,:r,:st,:m)"),
                {"s": source, "r": rows, "st": status, "m": message}
            )
    except Exception:
        pass


def main():
    # Allow passing file path as argument, otherwise use LT10_FILE constant
    filepath = sys.argv[1] if len(sys.argv) > 1 else LT10_FILE

    if not os.path.exists(filepath):
        print(f"File not found: {filepath}")
        print(f"Edit LT10_FILE at the top of this script, or pass the path as an argument:")
        print(f"  python ingest_lt10.py \"C:\\path\\to\\your_lt10.xlsx\"")
        sys.exit(1)

    engine = create_engine(load_env_db())
    try:
        df      = read_lt10(filepath)
        rows    = upsert_stock(engine, df)
        log_import(engine, filepath, rows, "OK", "Stock imported from LT10")
        print(f"\n[OK] Stock import complete at {datetime.now():%Y-%m-%d %H:%M}")
        print(f"  Total unique materials with stock: {df['material_code'].nunique()}")
    except Exception as exc:
        log_import(engine, filepath, 0, "FAILED", str(exc))
        print(f"\n[FAILED] Import failed: {exc}")
        raise


if __name__ == "__main__":
    main()
