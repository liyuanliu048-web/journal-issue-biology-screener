#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
except ImportError as exc:  # pragma: no cover - dependency failure path
    raise SystemExit(
        "openpyxl is required for Excel export. Install it with `pip install openpyxl`."
    ) from exc


ARTICLE_HEADERS = [
    "journal",
    "publisher",
    "volume",
    "issue",
    "published_date",
    "title",
    "subtitle",
    "doi",
    "doi_url",
    "article_url",
    "type",
    "biology_domain",
    "confidence",
    "include_reason",
    "evidence",
    "subjects",
    "author_display",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export curated biology article JSON to an Excel workbook."
    )
    parser.add_argument(
        "--input-json",
        required=True,
        help="Curated biology JSON path.",
    )
    parser.add_argument(
        "--output-xlsx",
        required=True,
        help="Output .xlsx path.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite the output workbook if it already exists.",
    )
    return parser.parse_args()


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def normalize_list(value: Any) -> str:
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            if isinstance(item, dict):
                result.append(
                    "; ".join(f"{key}={stringify(cell)}" for key, cell in item.items() if cell not in ("", [], {}, None))
                )
            else:
                result.append(stringify(item))
        return " | ".join(part for part in result if part)
    return stringify(value)


def stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, list):
        return normalize_list(value)
    return str(value)


def extract_articles(payload: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)], {}

    if not isinstance(payload, dict):
        raise ValueError("Input JSON must be an object or a list of article objects.")

    if isinstance(payload.get("articles"), list):
        articles = [item for item in payload["articles"] if isinstance(item, dict)]
        return articles, payload

    if isinstance(payload.get("included_articles"), list):
        articles = [item for item in payload["included_articles"] if isinstance(item, dict)]
        return articles, payload

    raise ValueError("Input JSON did not contain an `articles` or `included_articles` list.")


def flatten_article(article: dict[str, Any]) -> list[str]:
    screening = article.get("screening")
    if not isinstance(screening, dict):
        screening = {}

    return [
        stringify(article.get("journal")),
        stringify(article.get("publisher")),
        stringify(article.get("volume")),
        stringify(article.get("issue")),
        stringify(article.get("published_date")),
        stringify(article.get("title")),
        stringify(article.get("subtitle")),
        stringify(article.get("doi")),
        stringify(article.get("doi_url")),
        stringify(article.get("article_url")),
        stringify(article.get("type")),
        stringify(article.get("biology_domain") or screening.get("biology_domain")),
        stringify(article.get("confidence") or screening.get("confidence")),
        stringify(article.get("include_reason") or screening.get("include_reason")),
        normalize_list(article.get("evidence") or screening.get("evidence") or []),
        normalize_list(article.get("subjects") or []),
        stringify(article.get("author_display")),
    ]


def autosize_worksheet(worksheet) -> None:
    for column_cells in worksheet.columns:
        max_length = 0
        column_letter = column_cells[0].column_letter
        for cell in column_cells:
            value = "" if cell.value is None else str(cell.value)
            max_length = max(max_length, len(value))
        worksheet.column_dimensions[column_letter].width = min(max(max_length + 2, 12), 60)


def add_summary_sheet(workbook: Workbook, payload: dict[str, Any], input_json: Path) -> None:
    summary_sheet = workbook.create_sheet("summary")
    summary_sheet.append(["key", "value"])
    summary_sheet["A1"].font = Font(bold=True)
    summary_sheet["B1"].font = Font(bold=True)

    summary_rows: list[tuple[str, str]] = [
        ("exported_at_utc", utc_now()),
        ("input_json", str(input_json)),
    ]

    for key in ("generated_at_utc",):
        if key in payload:
            summary_rows.append((key, stringify(payload.get(key))))

    for section_name in ("input", "journal", "summary"):
        section = payload.get(section_name)
        if not isinstance(section, dict):
            continue
        for key, value in section.items():
            summary_rows.append((f"{section_name}.{key}", stringify(value)))

    for key, value in summary_rows:
        summary_sheet.append([key, value])

    autosize_worksheet(summary_sheet)


def main() -> int:
    args = parse_args()
    input_path = Path(args.input_json).expanduser().resolve()
    output_path = Path(args.output_xlsx).expanduser().resolve()

    if not input_path.is_file():
        raise SystemExit(f"Input JSON not found: {input_path}")
    if output_path.exists() and not args.overwrite:
        raise SystemExit(
            f"Output already exists: {output_path}. Re-run with --overwrite to replace it."
        )

    payload = load_json(input_path)
    articles, context = extract_articles(payload)
    if not articles:
        raise SystemExit("No article rows were found in the curated JSON.")

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "articles"
    sheet.append(ARTICLE_HEADERS)

    header_fill = PatternFill(fill_type="solid", fgColor="D9EAF7")
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = header_fill

    for article in articles:
        sheet.append(flatten_article(article))

    sheet.auto_filter.ref = sheet.dimensions
    sheet.freeze_panes = "A2"
    autosize_worksheet(sheet)
    add_summary_sheet(workbook, context, input_path)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    print(f"Exported {len(articles)} article rows to: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
