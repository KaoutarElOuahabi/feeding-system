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

# Column positions (0-based index) — safer than names due to duplicate "Storage Type"
COL_IDX = {
    "storage_bin":    1,   # Storage Bin
    "storage_type":   2,   # Storage Type (first occurrence)
    "material_code":  3,   # Material
    "quantity":       5,   # Available stock
    "uom":            6,   # Base Unit of Measure
    "hu":             7,   # Storage Unit (HU / box barcode)
    "batch":          8,   # Batch
}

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
                   dtype={"Material": str, "Storage Unit": str})

    # Extract only the columns we need by position
    df = df[["Storage Bin", "Storage Type", "Material",
         "Available stock", "Base Unit of Measure",
         "Storage Unit"]].copy()
    df.columns = ["storage_bin", "storage_type", "material_code",
                "quantity", "uom", "hu"]
    df["batch"] = ""

    # Clean
    df["material_code"] = df["material_code"].astype(str).str.strip()
    df["storage_type"]  = df["storage_type"].astype(str).str.strip()
    df["storage_bin"]   = df["storage_bin"].astype(str).str.strip()
    # pandas keeps NaN through astype(str), so fill blanks first — hu is NOT NULL
    # in the DB and rows without a Storage Unit must collapse into the hu='' bucket.
    df["hu"]            = df["hu"].fillna("").astype(str).str.strip().replace("nan", "")
    df["batch"]         = df["batch"].fillna("").astype(str).str.strip().replace("nan", "")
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

        # One row per HU box — key is (storage_type, storage_bin, material_code, hu).
        # The warehouse scans an HU barcode to feed, so stock must be tracked per box.
        # Identical lines (same box split across rows) are summed; boxes with no HU
        # in the export collapse into a single hu='' bucket per bin.
        agg = (df.groupby(
                    ["storage_type", "storage_bin", "material_code", "hu"],
                    as_index=False, dropna=False)
                 ["quantity"].sum())

        inserted = 0
        for _, row in agg.iterrows():
            conn.execute(text("""
                INSERT INTO stock (material_code, storage_type, storage_bin, hu, quantity, last_updated)
                VALUES (:m, :t, :b, :hu, :q, :ts)
                ON CONFLICT (storage_type, storage_bin, material_code, hu)
                DO UPDATE SET quantity=EXCLUDED.quantity, last_updated=EXCLUDED.last_updated
            """), {
                "m": row["material_code"], "t": row["storage_type"],
                "b": row["storage_bin"],   "hu": row["hu"],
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
