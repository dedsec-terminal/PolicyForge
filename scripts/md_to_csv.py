"""Deterministic, escaped-pipe-aware Markdown table to CSV exporter for PolicyForge."""
from __future__ import annotations

import argparse
import csv
import io
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SEPARATOR_CELL_RE = re.compile(r"^:?-{2,}:?$")


def split_md_row(line: str) -> list[str]:
    """Split a Markdown table row into cells while preserving escaped pipes (\\|)."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    cells: list[str] = []
    buf: list[str] = []
    escaped = False
    for ch in stripped:
        if escaped:
            if ch == "|":
                buf.append("|")
            else:
                buf.append("\\" + ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == "|":
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if escaped:
        buf.append("\\")
    cells.append("".join(buf).strip())
    return cells


def is_separator_row(line: str) -> bool:
    """Return True only when every cell in a pipe row is a Markdown alignment divider (e.g. --- or :---)."""
    stripped = line.strip()
    if "|" not in stripped:
        return False
    cells = split_md_row(stripped)
    return bool(cells) and all(SEPARATOR_CELL_RE.match(c) for c in cells)


def clean_cell(text: str) -> str:
    """Strip inline Markdown emphasis/code markers deterministically."""
    text = text.strip()
    if text.startswith("`") and text.endswith("`") and text.count("`") == 2 and len(text) >= 2:
        text = text[1:-1]
    return re.sub(r"\*\*(.+?)\*\*", r"\1", text)


def extract_tables(md_text: str, target_header: str | None = None) -> list[list[str]]:
    """Extract uniform Markdown tables matching target_header (if given)."""
    lines = md_text.splitlines()
    rows: list[list[str]] = []
    header_added = False
    expected_width: int | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("|") and i + 1 < len(lines) and is_separator_row(lines[i + 1]):
            header_cells = [clean_cell(c) for c in split_md_row(stripped)]
            if target_header is None or target_header in " | ".join(header_cells):
                if not header_added:
                    rows.append(header_cells)
                    expected_width = len(header_cells)
                    header_added = True
                elif expected_width != len(header_cells):
                    raise ValueError(
                        f"Header width mismatch at line {i + 1}: expected {expected_width}, got {len(header_cells)}"
                    )
                i += 2
                while i < len(lines):
                    row_line = lines[i].strip()
                    if not row_line.startswith("|"):
                        break
                    if is_separator_row(row_line):
                        raise ValueError(f"Unexpected separator row inside table at line {i + 1}")
                    cells = [clean_cell(c) for c in split_md_row(row_line)]
                    if expected_width is not None and len(cells) != expected_width:
                        raise ValueError(
                            f"Ragged Markdown table row at line {i + 1}: expected {expected_width} cells, got {len(cells)}"
                        )
                    rows.append(cells)
                    i += 1
                continue
        i += 1
    return rows


def render_csv(rows: list[list[str]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerows(rows)
    return buf.getvalue()


def export_markdown_table(md_path: Path, csv_path: Path, target_header: str | None = None, check_only: bool = False) -> bool:
    """Export table to CSV or verify committed CSV matches without drift when check_only=True."""
    rows = extract_tables(md_path.read_text(encoding="utf-8"), target_header=target_header)
    rendered = render_csv(rows)
    if check_only:
        if not csv_path.is_file():
            return False
        existing = csv_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        return existing == rendered
    csv_path.write_text(rendered, encoding="utf-8", newline="\n")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true", help="Fail if committed CSVs differ from Markdown tables.")
    args = parser.parse_args()

    targets = [
        (args.root / "mapping/control-traceability-matrix.md", args.root / "mapping/control-traceability-matrix.csv", "Control ID | Policy / Control | Objective"),
        (args.root / "register/exception-log.md", args.root / "register/exception-log.csv", None),
        (args.root / "register/review-cadence-tracker.md", args.root / "register/review-cadence-tracker.csv", None),
    ]
    drift = []
    for md_p, csv_p, hdr in targets:
        ok = export_markdown_table(md_p, csv_p, target_header=hdr, check_only=args.check)
        if not ok:
            drift.append(csv_p.relative_to(args.root).as_posix())
    if drift:
        print(f"CSV drift detected in: {', '.join(drift)}")
        return 1
    print("OK: CSV exports verified." if args.check else "OK: CSV exports generated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
