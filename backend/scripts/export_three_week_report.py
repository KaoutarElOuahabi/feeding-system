"""Export a presentation-ready Excel workbook for the last N days (default: 21).

This script reads operational data directly from the app database and writes one
Excel file with multiple sheets so the team can present what happened during the
period and spot improvement areas quickly.

Usage (from backend/ with venv active):

    python scripts/export_three_week_report.py
    python scripts/export_three_week_report.py --days 21 --output exports/feeding_3weeks.xlsx
"""

from __future__ import annotations

import argparse
import pathlib
import sys
from datetime import UTC, datetime, timedelta

import pandas as pd
from openpyxl.utils import get_column_letter
from sqlalchemy.exc import OperationalError
from sqlalchemy import func, select
from sqlalchemy.orm import aliased

# Make the app package importable when run as a plain script.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app.core.database import SessionLocal
from app.models.feed_history import FeedHistory
from app.models.master_data import Material, PartNumber, ProductionLine
from app.models.requests import Request, RequestLine, Scan
from app.models.stock import Stock
from app.models.users import User


def _to_float(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    for col in columns:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    return df


def _export_frames(days: int) -> dict[str, pd.DataFrame]:
    now = datetime.now(UTC).replace(tzinfo=None)
    start_dt = now - timedelta(days=days)

    db = SessionLocal()
    try:
        requested_by = aliased(User)
        scanned_by = aliased(User)
        voided_by = aliased(User)

        requests_stmt = (
            select(
                Request.id.label("request_id"),
                Request.created_at.label("requested_at"),
                ProductionLine.name.label("production_line"),
                PartNumber.part_number.label("part_number"),
                RequestLine.id.label("request_line_id"),
                RequestLine.material_code.label("material_code"),
                Material.description.label("material_desc"),
                Material.uom.label("uom"),
                RequestLine.quantity.label("qty_requested"),
                RequestLine.qty_fed.label("qty_fed"),
                RequestLine.status.label("status"),
                RequestLine.prepared_at.label("prepared_at"),
                RequestLine.received_at.label("received_at"),
                Request.is_planned.label("is_planned"),
                Request.unplanned_status.label("unplanned_status"),
                Request.approved_at.label("approved_at"),
                Request.rejected_reason.label("rejected_reason"),
                Request.is_return.label("is_return"),
                Request.note.label("request_note"),
                requested_by.full_name.label("requested_by_name"),
                requested_by.personnel_id.label("requested_by_personnel_id"),
                requested_by.role.label("requested_by_role"),
            )
            .join(RequestLine, RequestLine.request_id == Request.id)
            .join(ProductionLine, ProductionLine.id == Request.production_line_id)
            .outerjoin(PartNumber, PartNumber.id == Request.part_number_id)
            .outerjoin(Material, Material.material_code == RequestLine.material_code)
            .join(requested_by, requested_by.id == Request.requested_by)
            .where(Request.created_at >= start_dt)
            .order_by(Request.created_at.desc(), Request.id.desc(), RequestLine.id.desc())
        )
        requests_df = pd.DataFrame(db.execute(requests_stmt).mappings().all())

        scans_stmt = (
            select(
                Scan.id.label("scan_id"),
                Scan.scanned_at.label("scanned_at"),
                Scan.request_line_id.label("request_line_id"),
                Request.id.label("request_id"),
                ProductionLine.name.label("production_line"),
                PartNumber.part_number.label("part_number"),
                RequestLine.material_code.label("material_code"),
                Material.description.label("material_desc"),
                Scan.hu.label("hu"),
                Scan.batch.label("batch"),
                Scan.storage_bin.label("storage_bin"),
                Scan.qty_scanned.label("qty_scanned"),
                Scan.voided.label("voided"),
                Scan.voided_at.label("voided_at"),
                scanned_by.full_name.label("scanned_by_name"),
                scanned_by.personnel_id.label("scanned_by_personnel_id"),
                voided_by.full_name.label("voided_by_name"),
            )
            .join(RequestLine, RequestLine.id == Scan.request_line_id)
            .join(Request, Request.id == RequestLine.request_id)
            .join(ProductionLine, ProductionLine.id == Request.production_line_id)
            .outerjoin(PartNumber, PartNumber.id == Request.part_number_id)
            .outerjoin(Material, Material.material_code == RequestLine.material_code)
            .join(scanned_by, scanned_by.id == Scan.scanned_by)
            .outerjoin(voided_by, voided_by.id == Scan.voided_by)
            .where(Scan.scanned_at >= start_dt)
            .order_by(Scan.scanned_at.desc(), Scan.id.desc())
        )
        scans_df = pd.DataFrame(db.execute(scans_stmt).mappings().all())

        feed_stmt = (
            select(
                FeedHistory.id.label("feed_history_id"),
                FeedHistory.feed_date.label("feed_date"),
                FeedHistory.fed_at.label("fed_at"),
                FeedHistory.production_line.label("production_line"),
                FeedHistory.part_number.label("part_number"),
                FeedHistory.material_code.label("material_code"),
                FeedHistory.material_desc.label("material_desc"),
                FeedHistory.hu.label("hu"),
                FeedHistory.batch.label("batch"),
                FeedHistory.qty.label("qty"),
                FeedHistory.uom.label("uom"),
                FeedHistory.fed_by_name.label("fed_by_name"),
                FeedHistory.fed_by_personnel_id.label("fed_by_personnel_id"),
                FeedHistory.request_line_id.label("request_line_id"),
                FeedHistory.qty_requested.label("qty_requested"),
            )
            .where(FeedHistory.fed_at >= start_dt)
            .order_by(FeedHistory.fed_at.desc(), FeedHistory.id.desc())
        )
        feed_df = pd.DataFrame(db.execute(feed_stmt).mappings().all())

        stock_stmt = (
            select(
                Stock.material_code.label("material_code"),
                Material.description.label("material_desc"),
                Material.uom.label("uom"),
                func.sum(Stock.quantity).label("qty_in_stock"),
                func.count().label("boxes_count"),
            )
            .outerjoin(Material, Material.material_code == Stock.material_code)
            .group_by(Stock.material_code, Material.description, Material.uom)
            .having(func.sum(Stock.quantity) > 0)
            .order_by(func.sum(Stock.quantity).desc())
        )
        stock_df = pd.DataFrame(db.execute(stock_stmt).mappings().all())
    finally:
        db.close()

    if requests_df.empty:
        requests_df = pd.DataFrame(
            columns=[
                "request_id",
                "requested_at",
                "production_line",
                "part_number",
                "request_line_id",
                "material_code",
                "material_desc",
                "uom",
                "qty_requested",
                "qty_fed",
                "status",
                "prepared_at",
                "received_at",
                "is_planned",
                "unplanned_status",
                "approved_at",
                "rejected_reason",
                "is_return",
                "request_note",
                "requested_by_name",
                "requested_by_personnel_id",
                "requested_by_role",
            ]
        )

    if scans_df.empty:
        scans_df = pd.DataFrame(
            columns=[
                "scan_id",
                "scanned_at",
                "request_line_id",
                "request_id",
                "production_line",
                "part_number",
                "material_code",
                "material_desc",
                "hu",
                "batch",
                "storage_bin",
                "qty_scanned",
                "voided",
                "voided_at",
                "scanned_by_name",
                "scanned_by_personnel_id",
                "voided_by_name",
            ]
        )

    if feed_df.empty:
        feed_df = pd.DataFrame(
            columns=[
                "feed_history_id",
                "feed_date",
                "fed_at",
                "production_line",
                "part_number",
                "material_code",
                "material_desc",
                "hu",
                "batch",
                "qty",
                "uom",
                "fed_by_name",
                "fed_by_personnel_id",
                "request_line_id",
                "qty_requested",
            ]
        )

    if stock_df.empty:
        stock_df = pd.DataFrame(
            columns=["material_code", "material_desc", "uom", "qty_in_stock", "boxes_count"]
        )

    requests_df = _to_float(requests_df, ["qty_requested", "qty_fed"])
    scans_df = _to_float(scans_df, ["qty_scanned"])
    feed_df = _to_float(feed_df, ["qty", "qty_requested"])
    stock_df = _to_float(stock_df, ["qty_in_stock", "boxes_count"])

    requested_qty = float(requests_df["qty_requested"].sum())
    fed_qty = float(requests_df["qty_fed"].sum())
    fulfilled_pct = round((fed_qty / requested_qty * 100.0), 2) if requested_qty > 0 else 0.0

    completed_count = int((requests_df["status"] == "DONE").sum()) if not requests_df.empty else 0
    total_lines = int(len(requests_df))
    completion_pct = round((completed_count / total_lines * 100.0), 2) if total_lines > 0 else 0.0

    overdue_count = int(
        (
            (requests_df["status"].isin(["SENT", "IN_PROGRESS"]))
            & (requests_df["requested_at"].notna())
            & (pd.to_datetime(requests_df["requested_at"]) < now - timedelta(hours=2))
        ).sum()
    )

    unplanned_count = int((requests_df["is_planned"] == False).sum())  # noqa: E712
    voided_scans_count = int((scans_df["voided"] == True).sum())  # noqa: E712

    summary_df = pd.DataFrame(
        [
            {"metric": "Period start (UTC)", "value": start_dt.strftime("%Y-%m-%d %H:%M:%S")},
            {"metric": "Period end (UTC)", "value": now.strftime("%Y-%m-%d %H:%M:%S")},
            {"metric": "Request lines", "value": total_lines},
            {"metric": "Completed request lines (DONE)", "value": completed_count},
            {"metric": "Completion rate %", "value": completion_pct},
            {"metric": "Requested qty total", "value": round(requested_qty, 3)},
            {"metric": "Fed qty total", "value": round(fed_qty, 3)},
            {"metric": "Fulfillment %", "value": fulfilled_pct},
            {"metric": "Open > 2h (SENT/IN_PROGRESS)", "value": overdue_count},
            {"metric": "Unplanned request lines", "value": unplanned_count},
            {"metric": "Scans total", "value": int(len(scans_df))},
            {"metric": "Voided scans", "value": voided_scans_count},
            {"metric": "Feed history rows", "value": int(len(feed_df))},
            {"metric": "Live stock materials", "value": int(len(stock_df))},
        ]
    )

    req_daily = requests_df.copy()
    req_daily["day"] = pd.to_datetime(req_daily["requested_at"]).dt.date
    daily_requests = (
        req_daily.groupby("day", dropna=False)
        .agg(
            request_lines=("request_line_id", "count"),
            requested_qty=("qty_requested", "sum"),
            fed_qty=("qty_fed", "sum"),
        )
        .reset_index()
        .sort_values("day")
    )
    daily_requests["fulfillment_pct"] = (
        (daily_requests["fed_qty"] / daily_requests["requested_qty"].replace(0, pd.NA)) * 100.0
    ).fillna(0.0).round(2)

    if scans_df.empty:
        daily_scans = pd.DataFrame(columns=["day", "scans_count", "voided_scans", "qty_scanned"])
    else:
        scan_daily = scans_df.copy()
        scan_daily["day"] = pd.to_datetime(scan_daily["scanned_at"]).dt.date
        daily_scans = (
            scan_daily.groupby("day", dropna=False)
            .agg(
                scans_count=("scan_id", "count"),
                voided_scans=("voided", lambda s: int((s == True).sum())),  # noqa: E712
                qty_scanned=("qty_scanned", "sum"),
            )
            .reset_index()
            .sort_values("day")
        )

    daily_trend_df = daily_requests.merge(daily_scans, on="day", how="outer").sort_values("day")

    by_line_df = (
        requests_df.groupby("production_line", dropna=False)
        .agg(
            request_lines=("request_line_id", "count"),
            requested_qty=("qty_requested", "sum"),
            fed_qty=("qty_fed", "sum"),
            completed_lines=("status", lambda s: int((s == "DONE").sum())),
            unplanned_lines=("is_planned", lambda s: int((s == False).sum())),  # noqa: E712
        )
        .reset_index()
        .sort_values(["requested_qty", "request_lines"], ascending=[False, False])
    )
    by_line_df["fulfillment_pct"] = (
        (by_line_df["fed_qty"] / by_line_df["requested_qty"].replace(0, pd.NA)) * 100.0
    ).fillna(0.0).round(2)
    by_line_df["completion_pct"] = (
        (by_line_df["completed_lines"] / by_line_df["request_lines"].replace(0, pd.NA)) * 100.0
    ).fillna(0.0).round(2)

    by_material_df = (
        requests_df.groupby(["material_code", "material_desc", "uom"], dropna=False)
        .agg(
            request_lines=("request_line_id", "count"),
            requested_qty=("qty_requested", "sum"),
            fed_qty=("qty_fed", "sum"),
        )
        .reset_index()
        .sort_values(["requested_qty", "request_lines"], ascending=[False, False])
    )
    by_material_df["fulfillment_pct"] = (
        (by_material_df["fed_qty"] / by_material_df["requested_qty"].replace(0, pd.NA)) * 100.0
    ).fillna(0.0).round(2)

    top_users_requests_df = (
        requests_df.groupby(["requested_by_name", "requested_by_personnel_id", "requested_by_role"], dropna=False)
        .agg(
            request_lines=("request_line_id", "count"),
            requested_qty=("qty_requested", "sum"),
        )
        .reset_index()
        .sort_values(["request_lines", "requested_qty"], ascending=[False, False])
    )

    if scans_df.empty:
        top_users_scans_df = pd.DataFrame(
            columns=["scanned_by_name", "scanned_by_personnel_id", "scans_count", "qty_scanned"]
        )
    else:
        top_users_scans_df = (
            scans_df[scans_df["voided"] == False]  # noqa: E712
            .groupby(["scanned_by_name", "scanned_by_personnel_id"], dropna=False)
            .agg(scans_count=("scan_id", "count"), qty_scanned=("qty_scanned", "sum"))
            .reset_index()
            .sort_values(["qty_scanned", "scans_count"], ascending=[False, False])
        )

    return {
        "Summary": summary_df,
        "Daily_Trend": daily_trend_df,
        "By_Line": by_line_df,
        "By_Material": by_material_df,
        "Top_Requesters": top_users_requests_df,
        "Top_Scanners": top_users_scans_df,
        "Request_Lines": requests_df,
        "Scans": scans_df,
        "Feed_History": feed_df,
        "Stock_Snapshot": stock_df,
    }


def _write_excel(output_path: pathlib.Path, frames: dict[str, pd.DataFrame]) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        for sheet, df in frames.items():
            safe_sheet = sheet[:31]
            df.to_excel(writer, sheet_name=safe_sheet, index=False)

            ws = writer.book[safe_sheet]
            ws.freeze_panes = "A2"

            for idx, col_name in enumerate(df.columns, start=1):
                max_len = max(
                    [len(str(col_name))]
                    + [len(str(v)) for v in df[col_name].head(300).fillna("").tolist()]
                )
                ws.column_dimensions[get_column_letter(idx)].width = min(
                    max(12, max_len + 2),
                    45,
                )


def _default_output_path(days: int) -> pathlib.Path:
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    return pathlib.Path("exports") / f"feeding_report_last_{days}_days_{stamp}.xlsx"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export feeding-system analysis workbook for presentation."
    )
    parser.add_argument(
        "--days",
        type=int,
        default=21,
        help="How many days back to export (default: 21).",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="",
        help="Output .xlsx path (default: exports/feeding_report_last_<days>_days_<timestamp>.xlsx).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.days <= 0:
        raise SystemExit("--days must be > 0")

    out = pathlib.Path(args.output) if args.output else _default_output_path(args.days)
    try:
        frames = _export_frames(args.days)
    except OperationalError as exc:
        raise SystemExit(
            "Database query failed. Ensure DATABASE_URL points to your deployed/staging "
            "database and that migrations are applied (tables like 'requests' must exist).\n"
            f"Details: {exc}"
        ) from exc
    _write_excel(out, frames)

    print(f"Excel report generated: {out.resolve()}")
    print("Sheets:", ", ".join(frames.keys()))


if __name__ == "__main__":
    main()
