"""Shared import logic for the weekly plan and LT10 stock spreadsheets.

The read/clean/upsert functions here are the single source of truth used by BOTH
the in-app upload endpoints (Stage E) and the CLI scripts (ingest_weekly_plan.py /
ingest_lt10.py). They take a SQLAlchemy ``Connection`` so they work equally on the
app's request session and on a standalone engine.

Material codes are always strings (leading zeros matter). Imports are atomic — the
caller runs them inside one transaction, so a validation error leaves no partial data.
"""

import os
from datetime import date, datetime, timedelta
from typing import NoReturn

import pandas as pd
import structlog
from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, sessionmaker

from app.core.dates import week_start
from app.models.stock import StockImportLog
from app.models.feed_history import FeedHistory
from app.models.master_data import Bom, DailyPlan, Material
from app.models.procurement import ProcurementRequest
from app.models.requests import RequestLine
from app.models.stock import Stock
from app.models.users import User
from app.schemas.imports import (
    ImportLogRead,
    ImportResult,
    MaterialCatalogHealth,
    MaterialCatalogRebuildResult,
)

logger = structlog.get_logger()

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
# Historical note: we used to drop some storage types at import-time.
# For master-data completeness and reference discoverability, LT10 import now
# keeps all positive-quantity rows regardless of storage type.

# --- Weekly plan ------------------------------------------------------------
PLAN_SHEET = "ROH Planning"
COL_FERT = "FERT"  # canonical name used internally for the finished good
# The finished-good (FERT) column. SAP's "ROH Planning" export heads it "Material";
# older/hand-made files use "FERT". Either is accepted and normalised to COL_FERT.
# The raw material is always "ROH & HALB" (COL_MATERIAL) — never confuse the two.
FERT_HEADERS = ["FERT", "Material"]
COL_LINE = "Production line"
COL_MATERIAL = "ROH & HALB"  # the raw / half material (ROH & HALB)
COL_QTY_PER = "Component Quantity Needed"  # optional; ignored if absent
# FERT is validated separately (via its aliases); these are the only hard
# requirements. Quantity-per-unit is OPTIONAL here — the Materials master
# (Materials tab / bulk import) is the single source of truth for a material's
# description and UoM, so the plan import never reads or writes either; it only
# needs to know which materials a FERT/line uses and how much is needed per
# day (the date columns).
PLAN_REQUIRED_COLUMNS = [COL_LINE, COL_MATERIAL]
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

    def _clean_sap_code(value: object, *, hu_width: int | None = None) -> str:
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
    df["storage_type"] = df["storage_type"].astype(str).str.strip()
    df["storage_bin"] = df["storage_bin"].astype(str).str.strip()
    # hu/batch are NOT NULL in the DB; rows without one collapse into the '' bucket.
    df["hu"] = df["hu"].apply(lambda x: _clean_sap_code(x, hu_width=10))
    df["batch"] = df["batch"].apply(_clean_sap_code)
    df["uom"] = df["uom"].fillna("PC").astype(str).str.strip()
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce").fillna(0)

    df = df[df["material_code"].str.len() > 0]
    df = df[~df["material_code"].isin({"nan", "0", ""})]
    df = df[df["quantity"] > 0]
    if df.empty:
        raise ValueError(
            "No usable stock rows found after cleaning (check the file's columns "
            "and that quantities are positive)."
        )
    return df


def upsert_stock(conn: Connection, df: pd.DataFrame) -> int:
    """Replace the stock snapshot from a cleaned LT10 dataframe; returns rows written.

    One row per HU box, keyed by (storage_type, storage_bin, material_code, hu,
    batch). The previous snapshot is fully deleted first — the latest LT10 file is
    the single source of truth, so anything not in this upload no longer exists in
    stock (no stale zero-quantity rows left behind from earlier uploads).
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

    # Full replace: this upload's snapshot takes the place of the previous one.
    conn.execute(text("DELETE FROM stock"))

    working = df.copy()
    # Treat empty batch as NULL for keying/duplicate prevention.
    working["batch_key"] = (
        working["batch"].replace("", None).where(working["batch"].notna(), None)
    )

    qty_agg = (
        working.groupby(
            ["storage_type", "storage_bin", "material_code", "hu", "batch_key"],
            as_index=False,
            dropna=False,
        )[
            "quantity"
        ].sum()
    )
    written = 0
    for _, row in qty_agg.iterrows():
        batch_key = row["batch_key"]
        batch_db = "" if pd.isna(batch_key) else str(batch_key)
        conn.execute(
            text(
                """
                INSERT INTO stock
                    (material_code, storage_type, storage_bin, hu, batch, quantity, last_updated)
                VALUES (:m, :t, :b, :hu, :batch, :q, :ts)
                ON CONFLICT (storage_type, storage_bin, material_code, hu, batch)
                DO UPDATE SET quantity = EXCLUDED.quantity,
                              last_updated = EXCLUDED.last_updated
                """
            ),
            {
                "m": row["material_code"],
                "t": row["storage_type"],
                "b": row["storage_bin"],
                "hu": row["hu"],
                "batch": batch_db,
                "q": float(row["quantity"]),
                "ts": now,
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
        # Context-managed so the file handle is released — on Windows a lingering
        # handle would block deleting the temp upload afterwards.
        with pd.ExcelFile(filepath) as xls:
            sheets = xls.sheet_names
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Could not read the Excel file: {exc}") from exc
    if PLAN_SHEET not in sheets:
        raise ValueError(
            f"Sheet '{PLAN_SHEET}' not found. Sheets present: {', '.join(map(str, sheets))}"
        )

    # Force str on every possible FERT header + the raw material so leading zeros
    # survive (unknown keys are ignored by pandas).
    df = pd.read_excel(
        filepath,
        sheet_name=PLAN_SHEET,
        dtype={**{h: str for h in FERT_HEADERS}, COL_MATERIAL: str},
    )

    # The FERT column may be headed "FERT" or "Material"; normalise to COL_FERT.
    fert_col = next((h for h in FERT_HEADERS if h in df.columns), None)
    missing = [c for c in PLAN_REQUIRED_COLUMNS if c not in df.columns]
    if fert_col is None:
        missing.insert(0, f"{COL_FERT} (or 'Material')")
    if missing:
        raise ValueError(
            "Plan sheet is missing expected column(s): " + ", ".join(missing)
        )
    if fert_col != COL_FERT:
        df = df.rename(columns={fert_col: COL_FERT})

    date_cols = [c for c in df.columns if isinstance(c, datetime)]
    if not date_cols:
        raise ValueError(
            "No date columns found in the plan sheet (expected datetime headers, "
            "e.g. 2026-06-08)."
        )

    df[COL_FERT] = df[COL_FERT].astype(str).str.strip()
    df[COL_MATERIAL] = df[COL_MATERIAL].astype(str).str.strip()
    df[COL_LINE] = df[COL_LINE].astype(str).str.strip()
    # Optional columns — only parsed if the sheet actually has them; never
    # required, never used to overwrite the Materials master (see note above).
    df[COL_QTY_PER] = (
        pd.to_numeric(df[COL_QTY_PER], errors="coerce") if COL_QTY_PER in df.columns else None
    )

    df = df[~df[COL_LINE].isin(SKIP_VALUES)]
    df = df[~df[COL_FERT].isin(SKIP_VALUES)]

    bom_df = (
        df[[COL_LINE, COL_FERT, COL_MATERIAL, COL_QTY_PER]]
        .drop_duplicates(subset=[COL_LINE, COL_FERT, COL_MATERIAL])
        .rename(columns={
            COL_LINE: "line_name", COL_FERT: "part_number", COL_MATERIAL: "material_code",
            COL_QTY_PER: "qty_per_unit",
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
    week_starts = sorted({week_start(d) for d in dates_in_file})
    week_start_date = week_starts[0] if week_starts else None
    week_end_date = (
        week_start_date + timedelta(days=6) if week_start_date is not None else None
    )

    line_ids: dict[str, int] = {}
    for line_name in bom_df["line_name"].unique():
        line_ids[line_name] = _get_or_create_id(
            conn,
            "SELECT id FROM production_lines WHERE name = :n",
            "INSERT INTO production_lines (name, is_active) VALUES (:n, true)",
            {"n": line_name},
        )

    # The Materials master (Materials tab / bulk import) owns description/UoM/
    # type/scope — this import only needs to guarantee the material_code row
    # exists so the BOM foreign key is valid. It never sets/overwrites those
    # fields, so every material always has exactly one place its info comes from.
    for material_code in bom_df["material_code"].unique():
        exists = conn.execute(
            text("SELECT 1 FROM materials WHERE material_code = :mc"),
            {"mc": material_code},
        ).first()
        if not exists:
            conn.execute(
                text("INSERT INTO materials (material_code) VALUES (:mc)"),
                {"mc": material_code},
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

    # Replace only the dates present in this import for the week(s) it covers.
    # That keeps mid-week changes scoped to the future dates you actually changed,
    # while leaving the rest of the same week intact unless it is explicitly updated.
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
        "week_start": week_start_date,
        "week_end": week_end_date,
        "weeks_covered": len(week_starts),
        "replaced_dates": dates_in_file,
    }


# ---------------------------------------------------------------------------
# Materials master (bulk fix for description/uom/material_type)
# ---------------------------------------------------------------------------
# This is a separate, deliberately simple import: it only ever UPSERTs rows in
# ``materials`` (never deletes), because material_code is referenced by FK from
# stock/bom/daily_plan/request_lines/scans/feed_history — removing a material row
# here would orphan history. Use this to bulk-correct the material catalog
# (unit of measure, description, FERT/HALB/ROH type) without waiting for the
# next weekly-plan/LT10 import to happen to touch those codes.
MATERIALS_SHEET = 0  # first sheet

# Accepted header names (case-insensitive), first match wins per field.
_MATERIALS_COLUMN_ALIASES: dict[str, list[str]] = {
    "material_code": ["material code", "material_code", "material"],
    "description": ["description", "material description"],
    "uom": ["uom", "unit", "unit of measure", "component uom"],
    "material_type": ["material type", "material_type", "type"],
    "request_scope": ["request scope", "request_scope", "scope", "requested by"],
}
VALID_MATERIAL_TYPES = {"FERT", "HALB", "ROH"}
# Which request screen should list the material as requestable: preparation-area
# only, team-leader only, or both. NULL/unrecognised = unclassified, treated as
# visible in BOTH pickers (fail open — never hide a not-yet-classified material).
VALID_REQUEST_SCOPES = {"PREP", "TL", "BOTH"}


def read_materials(filepath: str) -> pd.DataFrame:
    """Read + clean a materials-master Excel into (material_code, description, uom,
    material_type) rows. Raises ValueError with a clear message if invalid."""
    try:
        raw = pd.read_excel(filepath, sheet_name=MATERIALS_SHEET, header=0, dtype=str)
    except Exception as exc:  # noqa: BLE001 - surface a clean message to the user
        raise ValueError(f"Could not read the Excel file: {exc}") from exc

    lookup = {str(c).strip().lower(): c for c in raw.columns}
    resolved: dict[str, str] = {}
    for field, aliases in _MATERIALS_COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in lookup:
                resolved[field] = lookup[alias]
                break

    if "material_code" not in resolved:
        raise ValueError(
            "Materials file is missing a material code column "
            "(expected one of: Material code, Material)."
        )

    df = pd.DataFrame({"material_code": raw[resolved["material_code"]]})
    df["description"] = raw[resolved["description"]] if "description" in resolved else None
    df["uom"] = raw[resolved["uom"]] if "uom" in resolved else None
    df["material_type"] = raw[resolved["material_type"]] if "material_type" in resolved else None
    df["request_scope"] = raw[resolved["request_scope"]] if "request_scope" in resolved else None

    df["material_code"] = df["material_code"].astype(str).str.strip()
    df = df[~df["material_code"].isin({"", "nan", "None", "0"})]

    df["description"] = df["description"].apply(
        lambda v: None if v is None or pd.isna(v) else str(v).strip() or None
    )
    df["uom"] = df["uom"].apply(
        lambda v: None if v is None or pd.isna(v) else str(v).strip().upper() or None
    )

    def _clean_type(v: object) -> str | None:
        if v is None or pd.isna(v):
            return None
        cleaned = str(v).strip().upper()
        return cleaned if cleaned in VALID_MATERIAL_TYPES else None

    def _clean_scope(v: object) -> str | None:
        if v is None or pd.isna(v):
            return None
        cleaned = str(v).strip().upper()
        # Accept a few friendly synonyms in addition to the canonical values.
        if cleaned in {"PREPARATION", "PREPARER", "WAREHOUSE"}:
            return "PREP"
        if cleaned in {"TEAM LEADER", "TEAM_LEADER", "LEADER"}:
            return "TL"
        if cleaned in {"ALL", "BOTH"}:
            return "BOTH"
        return cleaned if cleaned in VALID_REQUEST_SCOPES else None

    df["material_type"] = df["material_type"].apply(_clean_type)
    df["request_scope"] = df["request_scope"].apply(_clean_scope)

    df = df.drop_duplicates(subset=["material_code"], keep="last")
    if df.empty:
        raise ValueError("No usable material rows found after cleaning.")
    return df


def upsert_materials(conn: Connection, df: pd.DataFrame) -> int:
    """Upsert the materials master catalog. Never deletes — only creates/updates
    the fields actually present (non-null) in the file, so a blank cell in the
    upload does NOT wipe out an existing value."""
    written = 0
    for _, row in df.iterrows():
        mc = row["material_code"]
        exists = conn.execute(
            text("SELECT 1 FROM materials WHERE material_code = :mc"), {"mc": mc}
        ).first()
        if exists:
            sets = []
            params: dict[str, object] = {"mc": mc}
            if row["description"] is not None:
                sets.append("description = :description")
                params["description"] = row["description"]
            if row["uom"] is not None:
                sets.append("uom = :uom")
                params["uom"] = row["uom"]
            if row["material_type"] is not None:
                sets.append("material_type = :material_type")
                params["material_type"] = row["material_type"]
            if row["request_scope"] is not None:
                sets.append("request_scope = :request_scope")
                params["request_scope"] = row["request_scope"]
            if sets:
                conn.execute(
                    text(f"UPDATE materials SET {', '.join(sets)} WHERE material_code = :mc"),
                    params,
                )
        else:
            conn.execute(
                text(
                    "INSERT INTO materials "
                    "(material_code, description, uom, material_type, request_scope) "
                    "VALUES (:mc, :description, :uom, :material_type, :request_scope)"
                ),
                {
                    "mc": mc,
                    "description": row["description"],
                    "uom": row["uom"],
                    "material_type": row["material_type"],
                    "request_scope": row["request_scope"],
                },
            )
        written += 1
    return written


def run_materials_import(
    db: Session, filepath: str, source_file: str, user_id: int | None
) -> ImportResult:
    """Import a materials-master Excel uploaded through the app; returns a summary."""
    try:
        df = read_materials(filepath)
        rows = upsert_materials(db.connection(), df)
    except ValueError as exc:
        _fail(db, "materials", source_file, str(exc), user_id)
    except Exception as exc:  # noqa: BLE001 - surface the real unexpected failure
        db.rollback()
        log_import(
            db,
            import_type="materials",
            source_file=source_file,
            rows_loaded=0,
            status="FAILED",
            message=str(exc),
            imported_by=user_id,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Materials import failed: {exc}",
        ) from exc

    message = f"{rows} materials upserted"
    log_import(
        db,
        import_type="materials",
        source_file=source_file,
        rows_loaded=rows,
        status="OK",
        message=message,
        imported_by=user_id,
    )
    db.commit()
    return ImportResult(
        import_type="materials",
        source_file=source_file,
        status="OK",
        rows_loaded=rows,
        message=message,
    )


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


# ---------------------------------------------------------------------------
# In-app upload orchestration (Stage E)
# ---------------------------------------------------------------------------
# These run the SAME read/clean/upsert logic as the CLI, but inside the request's
# session so the whole import is one transaction: a validation error rolls back
# any partial write (nothing is half-imported), and either way the attempt is
# recorded in the audit log. A bad file surfaces as HTTP 400 with a clear message.
def _fail(
    db: Session, import_type: str, source_file: str, message: str, user_id: int | None
) -> NoReturn:
    """Roll back any partial write, log the FAILED attempt, raise HTTP 400."""
    db.rollback()
    log_import(
        db,
        import_type=import_type,
        source_file=source_file,
        rows_loaded=0,
        status="FAILED",
        message=message,
        imported_by=user_id,
    )
    db.commit()
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)


def run_lt10_import(
    db: Session, filepath: str, source_file: str, user_id: int | None
) -> ImportResult:
    """Import an LT10 stock export uploaded through the app; returns a summary."""
    try:
        df = read_lt10(filepath)
        rows = upsert_stock(db.connection(), df)
    except ValueError as exc:
        _fail(db, "lt10", source_file, str(exc), user_id)
    except Exception as exc:  # noqa: BLE001 - surface the real unexpected failure
        db.rollback()
        log_import(
            db,
            import_type="lt10",
            source_file=source_file,
            rows_loaded=0,
            status="FAILED",
            message=str(exc),
            imported_by=user_id,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"LT10 import failed: {exc}",
        ) from exc

    materials = int(df["material_code"].nunique())
    message = f"{materials} materials, {rows} stock rows updated"
    log_import(
        db,
        import_type="lt10",
        source_file=source_file,
        rows_loaded=rows,
        status="OK",
        message=message,
        imported_by=user_id,
    )
    db.commit()
    return ImportResult(
        import_type="lt10",
        source_file=source_file,
        status="OK",
        rows_loaded=rows,
        message=message,
    )


def run_plan_import(
    db: Session, filepath: str, source_file: str, user_id: int | None
) -> ImportResult:
    """Import a weekly plan (ROH Planning sheet) uploaded through the app."""
    try:
        daily_df, bom_df = read_plan(filepath)
        summary = upsert_plan(db.connection(), daily_df, bom_df)
    except ValueError as exc:
        _fail(db, "plan", source_file, str(exc), user_id)

    rows = summary["daily_rows"]
    message = (
        f"{rows} rows, week {summary['week_start']:%b %d}–{summary['week_end']:%b %d}, "
        f"{summary['lines']} lines, {summary['materials']} materials"
    )
    log_import(
        db,
        import_type="plan",
        source_file=source_file,
        rows_loaded=rows,
        status="OK",
        message=message,
        imported_by=user_id,
    )
    db.commit()
    return ImportResult(
        import_type="plan",
        source_file=source_file,
        status="OK",
        rows_loaded=rows,
        message=message,
    )


# ---------------------------------------------------------------------------
# Background plan import (Stage V1 — large plans exceed the request timeout)
# ---------------------------------------------------------------------------
# A real weekly plan (≈1900 rows / 35 lines) takes longer than the platform's
# HTTP request timeout, so the upload endpoint returns 202 immediately and runs
# the import in a BackgroundTask. The job records its outcome on a PENDING
# ``stock_import_log`` row (its id is the job_id the client polls).
def create_pending_import(
    db: Session, *, import_type: str, source_file: str, user_id: int | None
) -> int:
    """Insert a PENDING log row and return its id (the job_id)."""
    row = StockImportLog(
        import_type=import_type,
        source_file=source_file,
        rows_loaded=0,
        status="PENDING",
        message="Import queued…",
        imported_by=user_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _finish_import(
    db: Session, job_id: int, *, status: str, rows: int, message: str
) -> None:
    """Flip the PENDING job row to its terminal state (OK/FAILED)."""
    row = db.get(StockImportLog, job_id)
    if row is not None:
        row.status = status
        row.rows_loaded = rows
        row.message = message
        db.commit()


def _cleanup_temp(path: str) -> None:
    """Best-effort delete of the temp upload once the job is done."""
    try:
        os.unlink(path)
    except OSError:
        pass


def run_plan_import_job(
    session_factory: sessionmaker,
    job_id: int,
    filepath: str,
    source_file: str,
    user_id: int | None,
) -> None:
    """BackgroundTask worker: import the plan on its OWN session and record the
    result on the PENDING ``job_id`` row. Never raises — the outcome lives in the
    log so the client learns it by polling. Always deletes the temp upload.

    The request's session is already closed by the time this runs, so the caller
    passes a sessionmaker bound to the same engine (works in prod and under the
    test DB override).
    """
    db = session_factory()
    try:
        try:
            daily_df, bom_df = read_plan(filepath)
            summary = upsert_plan(db.connection(), daily_df, bom_df)
        except Exception as exc:  # noqa: BLE001 — any failure marks the job FAILED
            db.rollback()
            logger.warning("plan_import_failed", job_id=job_id, error=str(exc))
            _finish_import(db, job_id, status="FAILED", rows=0, message=str(exc))
            return
        rows = summary["daily_rows"]
        message = (
            f"{rows} rows, week {summary['week_start']:%b %d}–{summary['week_end']:%b %d}, "
            f"{summary['lines']} lines, {summary['materials']} materials"
        )
        _finish_import(db, job_id, status="OK", rows=rows, message=message)
    finally:
        db.close()
        _cleanup_temp(filepath)


def get_plan_import_status(db: Session, job_id: int) -> StockImportLog | None:
    """The plan import log row for ``job_id``, or None if unknown/not a plan."""
    row = db.get(StockImportLog, job_id)
    if row is None or row.import_type != "plan":
        return None
    return row


def get_lt10_import_status(db: Session, job_id: int) -> StockImportLog | None:
    """The LT10 refresh log row for ``job_id``, or None if unknown/not LT10."""
    row = db.get(StockImportLog, job_id)
    if row is None or row.import_type != "lt10":
        return None
    return row


def import_history(db: Session, limit: int = 50) -> list[ImportLogRead]:
    """Recent import attempts (plan + LT10), newest first, with who ran each."""
    rows = db.execute(
        select(StockImportLog, User.full_name)
        .join(User, User.id == StockImportLog.imported_by, isouter=True)
        # id breaks ties when several imports land in the same clock second.
        .order_by(StockImportLog.imported_at.desc(), StockImportLog.id.desc())
        .limit(limit)
    ).all()
    return [
        ImportLogRead(
            id=log.id,
            import_type=log.import_type,
            source_file=log.source_file,
            rows_loaded=log.rows_loaded,
            status=log.status,
            message=log.message,
            imported_by_name=name,
            imported_at=log.imported_at,
        )
        for log, name in rows
    ]


def _operational_material_codes(db: Session) -> set[str]:
    codes: set[str] = set()
    sources = [
        select(Stock.material_code).distinct(),
        select(DailyPlan.material_code).distinct(),
        select(Bom.material_code).distinct(),
        select(RequestLine.material_code).distinct(),
        select(FeedHistory.material_code).distinct(),
        select(ProcurementRequest.material_code).distinct(),
    ]
    for stmt in sources:
        codes.update(db.scalars(stmt).all())
    return {c for c in codes if c}


def material_catalog_health(db: Session) -> MaterialCatalogHealth:
    total_materials = db.scalar(select(text("count(*)")).select_from(Material)) or 0
    missing_descriptions = (
        db.scalar(
            select(text("count(*)")).select_from(Material).where(
                (Material.description.is_(None)) | (Material.description == "")
            )
        )
        or 0
    )
    missing_uom = (
        db.scalar(
            select(text("count(*)")).select_from(Material).where(
                (Material.uom.is_(None)) | (Material.uom == "")
            )
        )
        or 0
    )

    operation_codes = _operational_material_codes(db)
    catalog_codes = set(db.scalars(select(Material.material_code)).all())
    missing_in_catalog = len(operation_codes - catalog_codes)

    last_import_at = db.scalar(
        select(StockImportLog.imported_at)
        .where(StockImportLog.status == "OK")
        .order_by(StockImportLog.imported_at.desc(), StockImportLog.id.desc())
        .limit(1)
    )

    return MaterialCatalogHealth(
        total_materials=int(total_materials),
        missing_descriptions=int(missing_descriptions),
        missing_uom=int(missing_uom),
        references_in_operations=len(operation_codes),
        missing_in_catalog=missing_in_catalog,
        last_import_at=last_import_at,
    )


def rebuild_material_catalog(db: Session) -> MaterialCatalogRebuildResult:
    operation_codes = _operational_material_codes(db)
    if not operation_codes:
        return MaterialCatalogRebuildResult(
            created=0,
            updated_from_history=0,
            total_references_seen=0,
        )

    history_rows = db.execute(
        select(FeedHistory.material_code, FeedHistory.material_desc, FeedHistory.uom)
        .where(FeedHistory.material_code.in_(operation_codes))
        .order_by(FeedHistory.fed_at.desc())
    ).all()
    history_map: dict[str, tuple[str | None, str | None]] = {}
    for row in history_rows:
        if row.material_code not in history_map:
            history_map[row.material_code] = (row.material_desc, row.uom)

    existing = {
        m.material_code: m
        for m in db.scalars(
            select(Material).where(Material.material_code.in_(operation_codes))
        ).all()
    }

    created = 0
    updated = 0
    for code in sorted(operation_codes):
        hist_desc, hist_uom = history_map.get(code, (None, None))
        current = existing.get(code)
        if current is None:
            db.add(Material(material_code=code, description=hist_desc, uom=hist_uom))
            created += 1
            continue

        changed = False
        if (current.description is None or current.description == "") and hist_desc:
            current.description = hist_desc
            changed = True
        if (current.uom is None or current.uom == "") and hist_uom:
            current.uom = hist_uom
            changed = True
        if changed:
            updated += 1

    db.commit()
    return MaterialCatalogRebuildResult(
        created=created,
        updated_from_history=updated,
        total_references_seen=len(operation_codes),
    )
