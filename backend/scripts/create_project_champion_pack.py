"""Create the project champion management workbook.

Output workbook contains:
- Timeline with milestones and target dates
- Project team matrix (names/roles/contribution)
- OPL / Action plan tracker
- Weekly management review attendance (30-min rotating sessions)

Usage:
    python scripts/create_project_champion_pack.py
    python scripts/create_project_champion_pack.py --output ../exports/Feeding_Project_Champion_Pack.xlsx
"""

from __future__ import annotations

import argparse
import pathlib
from datetime import date, timedelta

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(color="FFFFFF", bold=True)
TITLE_FONT = Font(size=14, bold=True)
SUBTITLE_FONT = Font(size=10, italic=True, color="555555")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT_WRAP = Alignment(horizontal="left", vertical="top", wrap_text=True)


def style_header(ws, row: int, columns: int) -> None:
    for col in range(1, columns + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER


def autosize(ws, widths: dict[int, int]) -> None:
    for col, width in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = width


def add_timeline_sheet(wb: Workbook) -> None:
    ws = wb.active
    ws.title = "Timeline"

    ws["A1"] = "Feeding System - Project Timeline"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells("A1:H1")

    ws["A2"] = "Prepared for weekly management review (30 min rotation)"
    ws["A2"].font = SUBTITLE_FONT
    ws.merge_cells("A2:H2")

    headers = [
        "Milestone ID",
        "Milestone",
        "Scope / Deliverable",
        "Owner Role",
        "Start Date",
        "Target Date",
        "Status",
        "Notes",
    ]

    for i, h in enumerate(headers, start=1):
        ws.cell(row=4, column=i, value=h)
    style_header(ws, 4, len(headers))

    base = date.today()
    rows = [
        (
            "M1",
            "Staging data baseline",
            "Restore production backup to staging and verify login + core flows.",
            "Backend Lead",
            base,
            base + timedelta(days=4),
            "In Progress",
            "Needed for safe testing before production changes.",
        ),
        (
            "M2",
            "Warehouse scan data quality guard",
            "Deploy HU validation that blocks material-code-as-HU scans.",
            "Backend Lead",
            base,
            base + timedelta(days=6),
            "In Progress",
            "Prevents false feeding and request lock issues.",
        ),
        (
            "M3",
            "Production data correction",
            "Undo mistaken scans and re-validate affected material requests.",
            "Logistics + Admin",
            base + timedelta(days=1),
            base + timedelta(days=7),
            "Planned",
            "Use UI/API undo to preserve audit trail.",
        ),
        (
            "M4",
            "LT10 import robustness",
            "Ensure importer always captures real HU values and batch traceability.",
            "Backend + Planner",
            base + timedelta(days=4),
            base + timedelta(days=11),
            "Planned",
            "Avoid future scan source-data errors.",
        ),
        (
            "M5",
            "3-week analytics pack",
            "Generate Excel workbook with summary/trend/line/material/action tables.",
            "Project Champion",
            base,
            base + timedelta(days=2),
            "Done",
            "Initial workbook generated; waiting for production DB export.",
        ),
        (
            "M6",
            "Management go/no-go",
            "Review KPIs and decide release of improved version.",
            "Management + Champion",
            base + timedelta(days=12),
            base + timedelta(days=16),
            "Planned",
            "Decision based on OPL closure and KPI trend.",
        ),
    ]

    r = 5
    for row in rows:
        for c, val in enumerate(row, start=1):
            ws.cell(row=r, column=c, value=val)
            ws.cell(row=r, column=c).alignment = LEFT_WRAP
        r += 1

    autosize(
        ws,
        {1: 12, 2: 28, 3: 48, 4: 22, 5: 14, 6: 14, 7: 14, 8: 42},
    )
    ws.freeze_panes = "A5"


def add_team_sheet(wb: Workbook) -> None:
    ws = wb.create_sheet("Project_Team")

    ws["A1"] = "Feeding System - Project Team"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells("A1:H1")

    ws["A2"] = "Fill names in Name column; roles/contributions are pre-defined."
    ws["A2"].font = SUBTITLE_FONT
    ws.merge_cells("A2:H2")

    headers = [
        "Name",
        "Function",
        "Project Role",
        "Expected Contribution",
        "Allocation (%)",
        "Backup",
        "Email",
        "Remarks",
    ]
    for i, h in enumerate(headers, start=1):
        ws.cell(row=4, column=i, value=h)
    style_header(ws, 4, len(headers))

    rows = [
        (
            "TBD",
            "Project Champion",
            "Overall lead",
            "Coordinate timeline, OPL, and management reporting.",
            30,
            "TBD",
            "",
            "Single accountable owner for weekly reviews.",
        ),
        (
            "TBD",
            "Backend Engineer",
            "API + DB",
            "Implement validations, migrations, and reporting exports.",
            40,
            "TBD",
            "",
            "Focus on data integrity and release safety.",
        ),
        (
            "TBD",
            "Frontend Engineer",
            "UI/UX",
            "Improve warehouse and admin workflows, error visibility.",
            30,
            "TBD",
            "",
            "Prioritize usability for shopfloor users.",
        ),
        (
            "TBD",
            "Logistics Key User",
            "Process owner",
            "Validate feeding flow, scan behavior, and corrections.",
            20,
            "TBD",
            "",
            "Provides real operational feedback.",
        ),
        (
            "TBD",
            "Procurement Key User",
            "Control owner",
            "Validate unplanned approvals and freeze rules.",
            15,
            "TBD",
            "",
            "Ensures policy-compliant consumption control.",
        ),
        (
            "TBD",
            "IT/DevOps",
            "Deployment support",
            "Manage Railway/DB env, backups, monitoring and rollback.",
            15,
            "TBD",
            "",
            "Owns production reliability.",
        ),
    ]

    r = 5
    for row in rows:
        for c, val in enumerate(row, start=1):
            ws.cell(row=r, column=c, value=val)
            ws.cell(row=r, column=c).alignment = LEFT_WRAP
        r += 1

    autosize(ws, {1: 20, 2: 20, 3: 20, 4: 50, 5: 14, 6: 18, 7: 28, 8: 36})
    ws.freeze_panes = "A5"


def add_opl_sheet(wb: Workbook) -> None:
    ws = wb.create_sheet("OPL_Action_Plan")

    ws["A1"] = "Open Point List (OPL) / Action Plan"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells("A1:J1")

    ws["A2"] = "Weekly update required before management review."
    ws["A2"].font = SUBTITLE_FONT
    ws.merge_cells("A2:J2")

    headers = [
        "Action ID",
        "Category",
        "Action / Open Point",
        "Owner",
        "Support",
        "Due Date",
        "Status",
        "Priority",
        "Last Update",
        "Comment / Risk",
    ]
    for i, h in enumerate(headers, start=1):
        ws.cell(row=4, column=i, value=h)
    style_header(ws, 4, len(headers))

    base = date.today()
    rows = [
        (
            "A-001",
            "Data",
            "Connect export/report script to production database and regenerate 3-week analytics.",
            "Project Champion",
            "IT/DevOps",
            base + timedelta(days=1),
            "Open",
            "High",
            base,
            "Current local export has no operational request/scan records.",
        ),
        (
            "A-002",
            "Quality",
            "Deploy backend HU validation to block material code scans as HU.",
            "Backend Engineer",
            "Logistics",
            base + timedelta(days=3),
            "In Progress",
            "High",
            base,
            "Regression tests already available.",
        ),
        (
            "A-003",
            "Data Correction",
            "Undo mistaken production scans and verify qty_fed recalculation.",
            "Logistics",
            "Admin",
            base + timedelta(days=3),
            "Open",
            "High",
            base,
            "Must be done before re-scanning actual HUs.",
        ),
        (
            "A-004",
            "Import",
            "Review LT10 import mapping to ensure HU values come from Storage Unit field.",
            "Backend Engineer",
            "Planner",
            base + timedelta(days=5),
            "Open",
            "Medium",
            base,
            "Prevents recurrence of wrong HU source.",
        ),
        (
            "A-005",
            "Governance",
            "Run weekly 30-min review and close overdue actions.",
            "Project Champion",
            "Management",
            base + timedelta(days=7),
            "Open",
            "Medium",
            base,
            "Use this sheet as meeting backbone.",
        ),
    ]

    r = 5
    for row in rows:
        for c, val in enumerate(row, start=1):
            ws.cell(row=r, column=c, value=val)
            ws.cell(row=r, column=c).alignment = LEFT_WRAP
        r += 1

    autosize(ws, {1: 10, 2: 14, 3: 54, 4: 20, 5: 18, 6: 14, 7: 14, 8: 12, 9: 14, 10: 44})
    ws.freeze_panes = "A5"


def add_attendance_sheet(wb: Workbook) -> None:
    ws = wb.create_sheet("Review_Attendance")

    ws["A1"] = "Weekly Management Review Attendance (30 min)"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells("A1:H1")

    ws["A2"] = "Rotation across 4 projects - mark attendance and outcome each week."
    ws["A2"].font = SUBTITLE_FONT
    ws.merge_cells("A2:H2")

    headers = [
        "Week #",
        "Review Date",
        "Project in Focus",
        "Presenter",
        "Attendees",
        "Attendance %",
        "Decision / Outcome",
        "Next Actions",
    ]
    for i, h in enumerate(headers, start=1):
        ws.cell(row=4, column=i, value=h)
    style_header(ws, 4, len(headers))

    # Start from next Monday for planning.
    today = date.today()
    next_monday = today + timedelta(days=(7 - today.weekday()) % 7)
    projects = [
        "Feeding System",
        "Project 2",
        "Project 3",
        "Project 4",
    ]

    rows = []
    for i in range(1, 13):
        project = projects[(i - 1) % len(projects)]
        rows.append(
            (
                i,
                next_monday + timedelta(days=(i - 1) * 7),
                project,
                "Project Champion" if project == "Feeding System" else "TBD",
                "",
                "",
                "",
                "",
            )
        )

    r = 5
    for row in rows:
        for c, val in enumerate(row, start=1):
            ws.cell(row=r, column=c, value=val)
            ws.cell(row=r, column=c).alignment = LEFT_WRAP
        r += 1

    autosize(ws, {1: 9, 2: 14, 3: 20, 4: 20, 5: 34, 6: 14, 7: 30, 8: 34})
    ws.freeze_panes = "A5"


def add_readme_sheet(wb: Workbook) -> None:
    ws = wb.create_sheet("How_to_Use")
    ws["A1"] = "How to use this workbook"
    ws["A1"].font = TITLE_FONT

    lines = [
        "1) Timeline: keep milestone dates and status updated weekly.",
        "2) Project_Team: replace TBD with actual names and contacts.",
        "3) OPL_Action_Plan: one line per open point/action; set owner + due date + status.",
        "4) Review_Attendance: fill participants and decisions during each 30-min review.",
        "5) Status values recommendation: Open, In Progress, Blocked, Done.",
        "6) Keep this file on the shared network as the single source for management review.",
    ]

    for i, line in enumerate(lines, start=3):
        ws.cell(row=i, column=1, value=line)
        ws.cell(row=i, column=1).alignment = LEFT_WRAP

    ws.column_dimensions["A"].width = 120


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create project champion workbook")
    parser.add_argument(
        "--output",
        type=str,
        default="../exports/Feeding_Project_Champion_Pack.xlsx",
        help="Output workbook path (default: ../exports/Feeding_Project_Champion_Pack.xlsx)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    out_path = pathlib.Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    add_timeline_sheet(wb)
    add_team_sheet(wb)
    add_opl_sheet(wb)
    add_attendance_sheet(wb)
    add_readme_sheet(wb)

    wb.save(out_path)
    print(f"Workbook generated: {out_path.resolve()}")


if __name__ == "__main__":
    main()
