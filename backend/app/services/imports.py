"""Shared import logic for the weekly plan and LT10 stock spreadsheets.

The read/clean/upsert functions here are the single source of truth used by BOTH
the in-app upload endpoints (Stage E) and the CLI scripts (ingest_weekly_plan.py /
ingest_lt10.py). They take a SQLAlchemy ``Connection`` so they work equally on the
app's request session and on a standalone engine.

Material codes are always strings (leading zeros matter). Imports are atomic — the
caller runs them inside one transaction, so a validation error leaves no partial data.
"""

from datetime import datetime

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from app.models.stock import StockImportLog

# --- LT10 stock -------------------------------------------------------------
LT10_SHEET = 0  # first sheet
# The 7 LT10 columns we read (by header). Everything else is ignored.
LT10_COLUMNS = [
    "Material",
    "Storage Type",
    "Storage Bin",
    "Storage Unit",
    "Available stock",
    "Base Unit of Measure",
    "Batch",
]
# Blocked / audit / quarantine / transit storage types we never feed from.
EXCLUDE_STORAGE_TYPES = {"981", "985", "986", "995", "999", "TMP"}

# --- Weekly plan ------------------------------------------------------------
PLAN_SHEET = "ROH Planning"
COL_FERT = "FERT"
COL_LINE = "Production line"
COL_MATERIAL = "ROH & HALB"
COL_DESCRIPTION = "Material description"
COL_QTY_PER = "Component Quantity Needed"
COL_UOM = "Component UoM"
PLAN_REQUIRED_COLUMNS = [COL_FERT, COL_LINE, COL_MATERIAL, COL_DESCRIPTION, COL_QTY_PER, COL_UOM]
SKIP_VALUES = {"0", "", "nan", "None", None}


# ---------------------------------------------------------------------------
# LT10 stock
# ---------------------------------------------------------------------------
def read_lt10(filepath: str) -> pd.DataFrame:
    """Read + clean the LT10 sheet into stock rows. Raises ValueError if invalid."""
    try:
        raw = pd.read_excel(
            filepath,
            sheet_name=LT10_SHEET,
            header=0,
            dtype={"Material": str, "Storage Unit": str, "Batch": str},
        )
    except Exception as exc:  # noqa: BLE001 — surface a clean message to the user
        raise ValueError(f"Could not read the Excel file: {exc}") from exc

    missing = [c for c in LT10_COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError(
            "LT10 file is missing expected column(s): " + ", ".join(missing)
        )

    df = raw[LT10_COLUMNS].copy()
    df.columns = [
        "material_code", "storage_type", "storage_bin",
        "hu", "quantity", "uom", "batch",
    ]

    df["material_code"] = df["material_code"].astype(str).str.strip()
    df["storage_type"] = df["storage_type"].astype(str).str.strip()
    df["storage_bin"] = df["storage_bin"].astype(str).str.strip()
    # hu/batch are NOT NULL in the DB; rows without one collapse into the '' bucket.
    df["hu"] = df["hu"].fillna("").astype(str).str.strip().replace("nan", "")
    df["batch"] = df["batch"].fillna("").astype(str).str.strip().replace("nan", "")
    df["uom"] = df["uom"].fillna("PC").astype(str).str.strip()
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce").fillna(0)

    df = df[df["material_code"].str.len() > 0]
    df = df[~df["material_code"].isin({"nan", "0", ""})]
    df = df[df["quantity"] > 0]
    df = df[~df["storage_type"].isin(EXCLUDE_STORAGE_TYPES)]

    if df.empty:
        raise ValueError(
            "No usable stock rows found after cleaning (check the file's columns "
            "and that quantities are positive)."
        )
    return df


def upsert_stock(conn: Connection, df: pd.DataFrame) -> int:
    """Replace the stock snapshot from a cleaned LT10 dataframe; returns rows written.

    One row per HU box, keyed by (storage_type, storage_bin, material_code, hu,
    batch). Existing stock is zeroed first so quantities not present in this file
    drop to 0 (the latest LT10 is the truth).
    """
    now = datetime.utcnow()

    # Ensure every material exists (fill its UoM if missing).
    for mc in df["material_code"].unique():
        uom = df[df["material_code"] == mc]["uom"].iloc[0]
        exists = conn.execute(
            text("SELECT 1 FROM materials WHERE material_code = :mc"), {"mc": mc}
        ).first()
        if exists:
            conn.execute(
                text(
                    "UPDATE materials SET uom = :u "
                    "WHERE material_code = :mc AND (uom IS NULL OR uom = '')"
                ),
                {"u": uom, "mc": mc},
            )
        else:
            conn.execute(
                text("INSERT INTO materials (material_code, uom) VALUES (:mc, :u)"),
                {"mc": mc, "u": uom},
            )

    conn.execute(text("UPDATE stock SET quantity = 0, last_updated = :ts"), {"ts": now})

    agg = df.groupby(
        ["storage_type", "storage_bin", "material_code", "hu", "batch"],
        as_index=False, dropna=False,
    )["quantity"].sum()

    written = 0
    for _, row in agg.iterrows():
        conn.execute(
            text(
                """
                INSERT INTO stock
                    (material_code, storage_type, storage_bin, hu, batch, quantity, last_updated)
                VALUES (:m, :t, :b, :hu, :batch, :q, :ts)
                ON CONFLICT (storage_type, storage_bin, material_code, hu, batch)
                DO UPDATE SET quantity = excluded.quantity, last_updated = excluded.last_updated
                """
            ),
            {
                "m": row["material_code"], "t": row["storage_type"], "b": row["storage_bin"],
                "hu": row["hu"], "batch": row["batch"], "q": float(row["quantity"]), "ts": now,
            },
        )
        written += 1
    return written


# ---------------------------------------------------------------------------
# Weekly plan
# ---------------------------------------------------------------------------
def read_plan(filepath: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read the ROH Planning sheet -> (daily_df, bom_df). Raises ValueError if invalid."""
    try:
        sheets = pd.ExcelFile(filepath).sheet_names
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Could not read the Excel file: {exc}") from exc
    if PLAN_SHEET not in sheets:
        raise ValueError(
            f"Sheet '{PLAN_SHEET}' not found. Sheets present: {', '.join(map(str, sheets))}"
        )

    df = pd.read_excel(
        filepath, sheet_name=PLAN_SHEET, dtype={COL_FERT: str, COL_MATERIAL: str}
    )

    missing = [c for c in PLAN_REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(
            "Plan sheet is missing expected column(s): " + ", ".join(missing)
        )

    date_cols = [c for c in df.columns if isinstance(c, datetime)]
    if not date_cols:
        raise ValueError(
            "No date columns found in the plan sheet (expected datetime headers, "
            "e.g. 2026-06-08)."
        )

    df[COL_FERT] = df[COL_FERT].astype(str).str.strip()
    df[COL_MATERIAL] = df[COL_MATERIAL].astype(str).str.strip()
    df[COL_LINE] = df[COL_LINE].astype(str).str.strip()
    df[COL_UOM] = df[COL_UOM].fillna("PC").astype(str).str.strip()
    df[COL_DESCRIPTION] = df[COL_DESCRIPTION].fillna("").astype(str).str.strip()
    df[COL_QTY_PER] = pd.to_numeric(df[COL_QTY_PER], errors="coerce")

    df = df[~df[COL_LINE].isin(SKIP_VALUES)]
    df = df[~df[COL_FERT].isin(SKIP_VALUES)]

    bom_df = (
        df[[COL_LINE, COL_FERT, COL_MATERIAL, COL_DESCRIPTION, COL_UOM, COL_QTY_PER]]
        .drop_duplicates(subset=[COL_LINE, COL_FERT, COL_MATERIAL])
        .rename(columns={
            COL_LINE: "line_name", COL_FERT: "part_number", COL_MATERIAL: "material_code",
            COL_DESCRIPTION: "description", COL_UOM: "uom", COL_QTY_PER: "qty_per_unit",
        })
    )

    melted = df.melt(
        id_vars=[COL_LINE, COL_FERT, COL_MATERIAL],
        value_vars=date_cols, var_name="plan_date", value_name="qty_needed",
    )
    melted["qty_needed"] = pd.to_numeric(melted["qty_needed"], errors="coerce").fillna(0)
    melted = melted[melted["qty_needed"] > 0]

    daily_df = (
        melted.groupby([COL_LINE, COL_FERT, COL_MATERIAL, "plan_date"], as_index=False)[
            "qty_needed"
        ].sum()
        .rename(columns={
            COL_LINE: "line_name", COL_FERT: "part_number", COL_MATERIAL: "material_code",
        })
    )
    daily_df["plan_date"] = daily_df["plan_date"].dt.date

    if daily_df.empty:
        raise ValueError("No planned quantities found in the date columns.")
    return daily_df, bom_df


def _get_or_create_id(conn: Connection, select_sql: str, insert_sql: str, params: dict) -> int:
    row = conn.execute(text(select_sql), params).first()
    if row:
        return row[0]
    conn.execute(text(insert_sql), params)
    return conn.execute(text(select_sql), params).first()[0]


def upsert_plan(conn: Connection, daily_df: pd.DataFrame, bom_df: pd.DataFrame) -> dict:
    """Write lines, materials, part numbers, BOM and the daily plan; return a summary.

    The daily_plan rows for the dates in this file are deleted and re-inserted, so
    re-importing the same week is safe and replaces the old plan.
    """
    dates_in_file = sorted(daily_df["plan_date"].unique())

    line_ids: dict[str, int] = {}
    for line_name in bom_df["line_name"].unique():
        line_ids[line_name] = _get_or_create_id(
            conn,
            "SELECT id FROM production_lines WHERE name = :n",
            "INSERT INTO production_lines (name, is_active) VALUES (:n, 1)",
            {"n": line_name},
        )

    mat_info = bom_df.groupby("material_code").first()[["description", "uom"]].reset_index()
    for _, row in mat_info.iterrows():
        exists = conn.execute(
            text("SELECT 1 FROM materials WHERE material_code = :mc"),
            {"mc": row["material_code"]},
        ).first()
        if exists:
            conn.execute(
                text("UPDATE materials SET description = :d, uom = :u WHERE material_code = :mc"),
                {"d": row["description"], "u": row["uom"], "mc": row["material_code"]},
            )
        else:
            conn.execute(
                text(
                    "INSERT INTO materials (material_code, description, uom) "
                    "VALUES (:mc, :d, :u)"
                ),
                {"mc": row["material_code"], "d": row["description"], "u": row["uom"]},
            )

    pn_ids: dict[tuple[str, str], int] = {}
    for _, row in bom_df[["part_number", "line_name"]].drop_duplicates().iterrows():
        lid = line_ids[row["line_name"]]
        pn_ids[(row["part_number"], row["line_name"])] = _get_or_create_id(
            conn,
            "SELECT id FROM part_numbers WHERE part_number = :pn AND production_line_id = :lid",
            "INSERT INTO part_numbers (part_number, production_line_id) VALUES (:pn, :lid)",
            {"pn": row["part_number"], "lid": lid},
        )

    new_bom = 0
    for _, row in bom_df.iterrows():
        pn_id = pn_ids[(row["part_number"], row["line_name"])]
        qty_per = None if pd.isna(row["qty_per_unit"]) else float(row["qty_per_unit"])
        exists = conn.execute(
            text("SELECT 1 FROM bom WHERE part_number_id = :pid AND material_code = :mc"),
            {"pid": pn_id, "mc": row["material_code"]},
        ).first()
        if exists:
            conn.execute(
                text(
                    "UPDATE bom SET qty_per_unit = :q "
                    "WHERE part_number_id = :pid AND material_code = :mc"
                ),
                {"q": qty_per, "pid": pn_id, "mc": row["material_code"]},
            )
        else:
            conn.execute(
                text(
                    "INSERT INTO bom (part_number_id, material_code, qty_per_unit) "
                    "VALUES (:pid, :mc, :q)"
                ),
                {"pid": pn_id, "mc": row["material_code"], "q": qty_per},
            )
            new_bom += 1

    for d in dates_in_file:
        conn.execute(text("DELETE FROM daily_plan WHERE plan_date = :d"), {"d": d})

    inserted = 0
    now = datetime.utcnow()
    for _, row in daily_df.iterrows():
        lid = line_ids.get(row["line_name"])
        pn_id = pn_ids.get((row["part_number"], row["line_name"]))
        if not lid or not pn_id:
            continue
        conn.execute(
            text(
                """
                INSERT INTO daily_plan
                    (plan_date, production_line_id, part_number_id,
                     material_code, qty_needed_today, created_at)
                VALUES (:d, :lid, :pid, :mc, :qty, :ts)
                """
            ),
            {
                "d": row["plan_date"], "lid": lid, "pid": pn_id,
                "mc": row["material_code"], "qty": float(row["qty_needed"]), "ts": now,
            },
        )
        inserted += 1

    return {
        "daily_rows": inserted,
        "lines": len(line_ids),
        "part_numbers": len(pn_ids),
        "materials": int(bom_df["material_code"].nunique()),
        "new_bom": new_bom,
        "date_start": dates_in_file[0],
        "date_end": dates_in_file[-1],
    }


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
def log_import(
    db: Session,
    *,
    import_type: str,
    source_file: str | None,
    rows_loaded: int,
    status: str,
    message: str,
    imported_by: int | None,
) -> None:
    """Append a row to the import audit log (caller controls the transaction)."""
    db.add(
        StockImportLog(
            import_type=import_type,
            source_file=source_file,
            rows_loaded=rows_loaded,
            status=status,
            message=message,
            imported_by=imported_by,
        )
    )
