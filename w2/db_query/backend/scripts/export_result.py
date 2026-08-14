#!/usr/bin/env python3
"""Export a QueryResult JSON (read from stdin) to a CSV or JSON file.

Invoked by the ``/dbq`` custom command. The backend already serializes
datetimes to ISO-8601 strings in the rows, so no extra type handling is
needed here — rows are plain JSON-ready dicts keyed by column name.

Usage (from PowerShell, after capturing a query result in ``$result``)::

    $result | ConvertTo-Json -Depth 10 | python export_result.py `
        --format csv --output exports/interview_db_20260814.csv

CSV uses ``utf-8-sig`` (BOM) so Excel opens Chinese text without garbling;
JSON preserves Unicode verbatim (``ensure_ascii=False``).
"""

import argparse
import csv
import json
import sys
from pathlib import Path


def export_csv(data: dict, output: Path) -> None:
    """Write rows to a CSV file. Column order follows ``columns`` if present."""
    columns = data.get("columns", [])
    rows = data.get("rows", [])

    # Column order: prefer the declared columns; fall back to the first row's keys.
    if columns:
        fieldnames = [c["name"] for c in columns]
    elif rows:
        fieldnames = list(rows[0].keys())
    else:
        fieldnames = []

    # newline="" is required by the csv module on Windows to avoid blank rows.
    with output.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=fieldnames, extrasaction="ignore"
        )
        writer.writeheader()
        for row in rows:
            # Normalize None to empty string for cleaner CSV output.
            writer.writerow({k: ("" if v is None else v) for k, v in row.items()})


def export_json(data: dict, output: Path) -> None:
    """Write a self-describing JSON document (columns + rows + query meta)."""
    payload = {
        "sql": data.get("sql"),
        "columns": data.get("columns", []),
        "rows": data.get("rows", []),
        "rowCount": data.get("rowCount", len(data.get("rows", []))),
        "executionTimeMs": data.get("executionTimeMs"),
    }
    with output.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export a QueryResult JSON (stdin) to CSV or JSON."
    )
    parser.add_argument("--format", choices=["csv", "json"], required=True)
    parser.add_argument(
        "--output", required=True, help="Destination file path"
    )
    args = parser.parse_args()

    # Read raw bytes and decode as UTF-8, then strip ALL leading BOMs.
    # Windows PowerShell 5.1 can prepend *multiple* UTF-8 BOMs (EF BB BF) when
    # piping to a native command; reading via the buffer avoids the platform
    # default codec (e.g. GBK on Chinese Windows), and lstrip("﻿") removes
    # every leading BOM however many PowerShell happened to emit.
    raw = sys.stdin.buffer.read().decode("utf-8").lstrip("﻿")
    if not raw.strip():
        print("ERROR: no input received on stdin", file=sys.stderr)
        sys.exit(1)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"ERROR: failed to parse JSON from stdin: {e}", file=sys.stderr)
        sys.exit(1)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    if args.format == "csv":
        export_csv(data, output)
    else:
        export_json(data, output)

    # Echo the absolute path so the calling command can report it to the user.
    print(str(output.resolve()))


if __name__ == "__main__":
    main()
