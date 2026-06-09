"""
Weekly Feeding Plan Importer
============================
Reads the "ROH Planning" sheet from your weekly Excel file
(e.g. weekly_feeding_data_.xlsx) and loads it into the app database.

Run once per week, after you receive the new planning file:
    python ingest_weekly_plan.py "C:\\path\\to\\weekly_feeding_data_W25.xlsx"

Requirements (already installed if you followed the project setup):
    pip install pandas openpyxl sqlalchemy python-dotenv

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
# Config
# ---------------------------------------------------------------------------
SHEET_NAME = "ROH Planning"

# Column names in the Excel file — change only if your file headers change
COL_FERT        = "FERT"
COL_LINE        = "Production line"
COL_MATERIAL    = "ROH & HALB"
COL_DESCRIPTION = "Material description"
COL_QTY_PER     = "Component Quantity Needed"
COL_UOM         = "Component UoM"
# The remaining columns are dates (datetime objects) — detected automatically

# Lines to skip (cleanup / placeholder values in the file)
SKIP_LINE_VALUES = {"0", "", "nan", None}
# ---------------------------------------------------------------------------


def load_env_db():
    """Load DATABASE_URL from the .env file in the same or parent folder."""
    for candidate in [Path(".env"), Path("../.env")]:
        if candidate.exists():
            load_dotenv(candidate)
            break
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL not found in .env — "
            "make sure you run this from the backend/ folder."
        )
    return url


def read_plan(filepath: str) -> pd.DataFrame:
    """
    Read the ROH Planning sheet and return a clean DataFrame with columns:
    plan_date | line_name | material_code | description | uom | qty_needed
    One row per (date, line, material) — shared RMs are aggregated (summed).
    """
    print(f"Reading: {filepath}")
    df = pd.read_excel(
        filepath,
        sheet_name=SHEET_NAME,
        dtype={COL_FERT: str, COL_MATERIAL: str},
    )

    # Identify the date columns (any column with a datetime header)
    date_cols = [c for c in df.columns if isinstance(c, datetime)]
    if not date_cols:
        raise ValueError(
            "No date columns found in the sheet. "
            "Expected columns with datetime headers (e.g. 2026-06-08)."
        )
    print(f"  Found {len(date_cols)} date columns: "
          f"{date_cols[0].date()} → {date_cols[-1].date()}")

    # Clean up
    df[COL_MATERIAL] = df[COL_MATERIAL].astype(str).str.strip()
    df[COL_LINE]     = df[COL_LINE].astype(str).str.strip()
    df[COL_UOM]      = df[COL_UOM].fillna("PC").astype(str).str.strip()
    df[COL_DESCRIPTION] = df[COL_DESCRIPTION].fillna("").astype(str).str.strip()

    # Skip rows with no real line name
    df = df[~df[COL_LINE].isin(SKIP_LINE_VALUES)]

    # Melt date columns into rows: one row per (line, material, date)
    id_cols = [COL_LINE, COL_MATERIAL, COL_DESCRIPTION, COL_UOM]
    melted = df.melt(
        id_vars=id_cols,
        value_vars=date_cols,
        var_name="plan_date",
        value_name="qty_needed",
    )

    # Keep only rows with a real planned quantity
    melted["qty_needed"] = pd.to_numeric(melted["qty_needed"], errors="coerce").fillna(0)
    melted = melted[melted["qty_needed"] > 0]

    # Aggregate shared RMs: same material + line + date from multiple FERTs → SUM
    result = (
        melted
        .groupby([COL_LINE, COL_MATERIAL, COL_DESCRIPTION, COL_UOM, "plan_date"],
                 as_index=False)["qty_needed"]
        .sum()
    )
    result = result.rename(columns={
        COL_LINE:        "line_name",
        COL_MATERIAL:    "material_code",
        COL_DESCRIPTION: "description",
        COL_UOM:         "uom",
    })
    result["plan_date"] = result["plan_date"].dt.date

    print(f"  {len(result)} plan rows after aggregation "
          f"({result['line_name'].nunique()} lines, "
          f"{result['material_code'].nunique()} materials, "
          f"{result['plan_date'].nunique()} days)")
    return result


def upsert_plan(engine, df: pd.DataFrame) -> None:
    """
    Write the plan to the database:
    - Auto-create production_lines and materials that don't exist yet.
    - Delete and re-insert daily_plan rows for the dates in this file
      (safe to re-run — replaces the old plan for the same week).
    """
    dates_in_file = sorted(df["plan_date"].unique())

    with engine.begin() as conn:
        # 1. Ensure production_lines exist, build a name → id map
        line_ids = {}
        for line_name in df["line_name"].unique():
            row = conn.execute(
                text("SELECT id FROM production_lines WHERE name = :n"),
                {"n": line_name}
            ).first()
            if row:
                line_ids[line_name] = row[0]
            else:
                result = conn.execute(
                    text("INSERT INTO production_lines (name, is_active) "
                         "VALUES (:n, 1) RETURNING id"),
                    {"n": line_name}
                )
                # SQLite uses lastrowid; SQL Server uses OUTPUT — handle both
                inserted = result.first()
                if inserted:
                    line_ids[line_name] = inserted[0]
                else:
                    line_ids[line_name] = conn.execute(
                        text("SELECT id FROM production_lines WHERE name = :n"),
                        {"n": line_name}
                    ).first()[0]
                print(f"  Created production line: {line_name}")

        # 2. Ensure materials exist with correct description and uom
        mat_info = (
            df.groupby("material_code")
            .first()[["description", "uom"]]
            .reset_index()
        )
        for _, row in mat_info.iterrows():
            existing = conn.execute(
                text("SELECT material_code FROM materials "
                     "WHERE material_code = :mc"),
                {"mc": row["material_code"]}
            ).first()
            if existing:
                # Update description/uom in case they changed
                conn.execute(
                    text("UPDATE materials SET description = :d, uom = :u "
                         "WHERE material_code = :mc"),
                    {"d": row["description"], "u": row["uom"],
                     "mc": row["material_code"]}
                )
            else:
                conn.execute(
                    text("INSERT INTO materials "
                         "(material_code, description, uom) "
                         "VALUES (:mc, :d, :u)"),
                    {"mc": row["material_code"], "d": row["description"],
                     "u": row["uom"]}
                )

        # 3. Delete existing daily_plan rows for the dates in this file
        #    so re-importing the same week is safe and clean.
        for d in dates_in_file:
            conn.execute(
                text("DELETE FROM daily_plan WHERE plan_date = :d"),
                {"d": d}
            )

        # 4. Insert the new plan rows
        inserted_count = 0
        for _, row in df.iterrows():
            line_id = line_ids.get(row["line_name"])
            if not line_id:
                continue
            conn.execute(
                text("""
                    INSERT INTO daily_plan
                        (plan_date, production_line_id, material_code,
                         qty_needed_today, created_at)
                    VALUES (:d, :lid, :mc, :qty, :ts)
                """),
                {
                    "d":   row["plan_date"],
                    "lid": line_id,
                    "mc":  row["material_code"],
                    "qty": float(row["qty_needed"]),
                    "ts":  datetime.utcnow(),
                }
            )
            inserted_count += 1

        print(f"  Inserted {inserted_count} daily_plan rows "
              f"for {len(dates_in_file)} days "
              f"({dates_in_file[0]} → {dates_in_file[-1]})")


def log_import(engine, filepath, rows, status, message):
    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO stock_import_log "
                     "(source_file, rows_loaded, status, message) "
                     "VALUES (:s, :r, :st, :m)"),
                {"s": str(filepath), "r": rows,
                 "st": status, "m": message}
            )
    except Exception:
        pass  # logging failure should not break the import


def main():
    if len(sys.argv) < 2:
        print("Usage: python ingest_weekly_plan.py <path_to_excel_file>")
        print("Example: python ingest_weekly_plan.py "
              '"C:\\Downloads\\weekly_feeding_data_W25.xlsx"')
        sys.exit(1)

    filepath = sys.argv[1]
    if not os.path.exists(filepath):
        print(f"File not found: {filepath}")
        sys.exit(1)

    db_url = load_env_db()
    engine = create_engine(db_url)

    try:
        df = read_plan(filepath)
        upsert_plan(engine, df)
        log_import(engine, filepath, len(df), "OK",
                   f"Weekly plan imported: {len(df)} rows")
        print(f"\n✓ Import complete at {datetime.now():%Y-%m-%d %H:%M}")

    except Exception as exc:
        log_import(engine, filepath, 0, "FAILED", str(exc))
        print(f"\n✗ Import failed: {exc}")
        raise


if __name__ == "__main__":
    main()
