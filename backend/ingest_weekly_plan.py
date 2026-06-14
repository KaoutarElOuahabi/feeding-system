"""
Weekly Feeding Plan Importer
============================
Reads the "ROH Planning" sheet from your weekly Excel file
(e.g. weekly_feeding_data_.xlsx) and loads it into the app database.

It populates, keeping the part-number (FERT) dimension:
  - production_lines      (Production line column)
  - materials             (ROH & HALB + description + UoM)
  - part_numbers          (FERT -> line)
  - bom                   (FERT -> material, qty per unit)
  - daily_plan            (per line + PART NUMBER + material + day)

Weekly limits are tracked per (part_number, material), so the daily_plan rows
are kept per FERT rather than pooled across FERTs.

Run once per week, after you receive the new planning file:
    python ingest_weekly_plan.py "C:\\path\\to\\weekly_feeding_data_W25.xlsx"

Run from the backend/ folder so it finds your .env file.
"""

import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
SHEET_NAME = "ROH Planning"

# Column names in the Excel file — change only if your file headers change
COL_FERT        = "FERT"               # the part number (column A)
COL_LINE        = "Production line"
COL_MATERIAL    = "ROH & HALB"         # the raw material (column C)
COL_DESCRIPTION = "Material description"
COL_QTY_PER     = "Component Quantity Needed"
COL_UOM         = "Component UoM"
# The remaining columns are dates (datetime objects) — detected automatically

# Values that mean "no real line / part number" (cleanup / placeholder rows)
SKIP_VALUES = {"0", "", "nan", "None", None}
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


def read_plan(filepath: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read the ROH Planning sheet and return (daily_df, bom_df).

    daily_df: one row per (line, part_number, material, date) with qty_needed > 0.
    bom_df:   one row per (line, part_number, material) with description/uom/qty_per.
    """
    print(f"Reading: {filepath}")
    df = pd.read_excel(
        filepath,
        sheet_name=SHEET_NAME,
        dtype={COL_FERT: str, COL_MATERIAL: str},
    )

    date_cols = [c for c in df.columns if isinstance(c, datetime)]
    if not date_cols:
        raise ValueError(
            "No date columns found in the sheet. "
            "Expected columns with datetime headers (e.g. 2026-06-08)."
        )
    print(f"  Found {len(date_cols)} date columns: "
          f"{date_cols[0].date()} -> {date_cols[-1].date()}")

    # Clean up (material codes stay strings — leading zeros matter).
    df[COL_FERT]        = df[COL_FERT].astype(str).str.strip()
    df[COL_MATERIAL]    = df[COL_MATERIAL].astype(str).str.strip()
    df[COL_LINE]        = df[COL_LINE].astype(str).str.strip()
    df[COL_UOM]         = df[COL_UOM].fillna("PC").astype(str).str.strip()
    df[COL_DESCRIPTION] = df[COL_DESCRIPTION].fillna("").astype(str).str.strip()
    df[COL_QTY_PER]     = pd.to_numeric(df[COL_QTY_PER], errors="coerce")

    # Skip rows with no real line or no real part number.
    df = df[~df[COL_LINE].isin(SKIP_VALUES)]
    df = df[~df[COL_FERT].isin(SKIP_VALUES)]

    # BOM: one row per (line, FERT, material) with its qty-per and metadata.
    bom_df = (
        df[[COL_LINE, COL_FERT, COL_MATERIAL, COL_DESCRIPTION, COL_UOM, COL_QTY_PER]]
        .drop_duplicates(subset=[COL_LINE, COL_FERT, COL_MATERIAL])
        .rename(columns={
            COL_LINE:        "line_name",
            COL_FERT:        "part_number",
            COL_MATERIAL:    "material_code",
            COL_DESCRIPTION: "description",
            COL_UOM:         "uom",
            COL_QTY_PER:     "qty_per_unit",
        })
    )

    # Daily plan: melt the date columns, keep planned quantities, per FERT.
    melted = df.melt(
        id_vars=[COL_LINE, COL_FERT, COL_MATERIAL],
        value_vars=date_cols,
        var_name="plan_date",
        value_name="qty_needed",
    )
    melted["qty_needed"] = pd.to_numeric(melted["qty_needed"], errors="coerce").fillna(0)
    melted = melted[melted["qty_needed"] > 0]

    daily_df = (
        melted
        .groupby([COL_LINE, COL_FERT, COL_MATERIAL, "plan_date"], as_index=False)["qty_needed"]
        .sum()
        .rename(columns={
            COL_LINE:     "line_name",
            COL_FERT:     "part_number",
            COL_MATERIAL: "material_code",
        })
    )
    daily_df["plan_date"] = daily_df["plan_date"].dt.date

    print(f"  {len(bom_df)} BOM rows "
          f"({bom_df['line_name'].nunique()} lines, "
          f"{bom_df['part_number'].nunique()} part numbers, "
          f"{bom_df['material_code'].nunique()} materials)")
    print(f"  {len(daily_df)} daily_plan rows "
          f"({daily_df['plan_date'].nunique()} days)")
    return daily_df, bom_df


def _get_or_create_id(conn, select_sql, insert_sql, params):
    """Return an existing row id, inserting first if it doesn't exist."""
    row = conn.execute(text(select_sql), params).first()
    if row:
        return row[0]
    conn.execute(text(insert_sql), params)
    return conn.execute(text(select_sql), params).first()[0]


def upsert_plan(engine, daily_df: pd.DataFrame, bom_df: pd.DataFrame) -> None:
    """Write lines, materials, part numbers, BOM and the daily plan.

    daily_plan rows for the dates in this file are deleted and re-inserted, so
    re-importing the same week is safe and replaces the old plan.
    """
    dates_in_file = sorted(daily_df["plan_date"].unique())

    with engine.begin() as conn:
        # 1. Production lines.
        line_ids: dict[str, int] = {}
        for line_name in bom_df["line_name"].unique():
            line_ids[line_name] = _get_or_create_id(
                conn,
                "SELECT id FROM production_lines WHERE name = :n",
                "INSERT INTO production_lines (name, is_active) VALUES (:n, true)",
                {"n": line_name},
            )

        # 2. Materials (refresh description/uom in case they changed).
        mat_info = bom_df.groupby("material_code").first()[["description", "uom"]].reset_index()
        for _, row in mat_info.iterrows():
            exists = conn.execute(
                text("SELECT 1 FROM materials WHERE material_code = :mc"),
                {"mc": row["material_code"]},
            ).first()
            if exists:
                conn.execute(
                    text("UPDATE materials SET description = :d, uom = :u "
                         "WHERE material_code = :mc"),
                    {"d": row["description"], "u": row["uom"], "mc": row["material_code"]},
                )
            else:
                conn.execute(
                    text("INSERT INTO materials (material_code, description, uom) "
                         "VALUES (:mc, :d, :u)"),
                    {"mc": row["material_code"], "d": row["description"], "u": row["uom"]},
                )

        # 3. Part numbers (FERT -> line).
        pn_ids: dict[tuple[str, str], int] = {}
        for _, row in bom_df[["part_number", "line_name"]].drop_duplicates().iterrows():
            lid = line_ids[row["line_name"]]
            pn_ids[(row["part_number"], row["line_name"])] = _get_or_create_id(
                conn,
                "SELECT id FROM part_numbers WHERE part_number = :pn AND production_line_id = :lid",
                "INSERT INTO part_numbers (part_number, production_line_id) VALUES (:pn, :lid)",
                {"pn": row["part_number"], "lid": lid},
            )

        # 4. BOM (FERT -> material, qty per unit).
        bom_count = 0
        for _, row in bom_df.iterrows():
            pn_id = pn_ids[(row["part_number"], row["line_name"])]
            qty_per = None if pd.isna(row["qty_per_unit"]) else float(row["qty_per_unit"])
            exists = conn.execute(
                text("SELECT 1 FROM bom WHERE part_number_id = :pid AND material_code = :mc"),
                {"pid": pn_id, "mc": row["material_code"]},
            ).first()
            if exists:
                conn.execute(
                    text("UPDATE bom SET qty_per_unit = :q "
                         "WHERE part_number_id = :pid AND material_code = :mc"),
                    {"q": qty_per, "pid": pn_id, "mc": row["material_code"]},
                )
            else:
                conn.execute(
                    text("INSERT INTO bom (part_number_id, material_code, qty_per_unit) "
                         "VALUES (:pid, :mc, :q)"),
                    {"pid": pn_id, "mc": row["material_code"], "q": qty_per},
                )
                bom_count += 1

        # 5. daily_plan: clear the file's dates, then insert per part number.
        for d in dates_in_file:
            conn.execute(text("DELETE FROM daily_plan WHERE plan_date = :d"), {"d": d})

        inserted = 0
        for _, row in daily_df.iterrows():
            lid = line_ids.get(row["line_name"])
            pn_id = pn_ids.get((row["part_number"], row["line_name"]))
            if not lid or not pn_id:
                continue
            conn.execute(
                text("""
                    INSERT INTO daily_plan
                        (plan_date, production_line_id, part_number_id,
                         material_code, qty_needed_today, created_at)
                    VALUES (:d, :lid, :pid, :mc, :qty, :ts)
                """),
                {
                    "d":   row["plan_date"],
                    "lid": lid,
                    "pid": pn_id,
                    "mc":  row["material_code"],
                    "qty": float(row["qty_needed"]),
                    "ts":  datetime.utcnow(),
                },
            )
            inserted += 1

        print(f"  Upserted {len(pn_ids)} part numbers, {bom_count} new BOM rows.")
        print(f"  Inserted {inserted} daily_plan rows "
              f"for {len(dates_in_file)} days "
              f"({dates_in_file[0]} -> {dates_in_file[-1]}).")


def log_import(engine, filepath, rows, status, message):
    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO stock_import_log "
                     "(source_file, rows_loaded, status, message) "
                     "VALUES (:s, :r, :st, :m)"),
                {"s": str(filepath), "r": rows, "st": status, "m": message},
            )
    except Exception:
        pass  # logging failure should not break the import


def main():
    if len(sys.argv) < 2:
        print("Usage: python ingest_weekly_plan.py <path_to_excel_file>")
        sys.exit(1)

    filepath = sys.argv[1]
    if not os.path.exists(filepath):
        print(f"File not found: {filepath}")
        sys.exit(1)

    engine = create_engine(load_env_db())
    try:
        daily_df, bom_df = read_plan(filepath)
        upsert_plan(engine, daily_df, bom_df)
        log_import(engine, filepath, len(daily_df), "OK",
                   f"Weekly plan imported: {len(daily_df)} daily rows, "
                   f"{bom_df['part_number'].nunique()} part numbers")
        print(f"\nImport complete at {datetime.now():%Y-%m-%d %H:%M}")
    except Exception as exc:
        log_import(engine, filepath, 0, "FAILED", str(exc))
        print(f"\nImport failed: {exc}")
        raise


if __name__ == "__main__":
    main()
