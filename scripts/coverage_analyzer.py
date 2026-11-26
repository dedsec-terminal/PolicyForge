"""Compute framework mapping coverage across PolicyForge's Control Traceability Matrix."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from md_to_csv import extract_tables

ISO_ANNEX_A_TOTAL = 93


def compute_coverage(root: Path = ROOT) -> dict[str, Any]:
    extracted = extract_tables(
        (root / "mapping/control-traceability-matrix.md").read_text(encoding="utf-8"),
        target_header="Control ID | Policy / Control | Objective",
    )
    if len(extracted) < 2:
        raise ValueError("Control Traceability Matrix table is missing or empty.")
    ctm_rows = extracted[1:]

    iso_refs: set[str] = set()
    nist_refs: set[str] = set()
    pci_refs: set[str] = set()
    dpdp_controls = 0
    gdpr_controls = 0

    for row in ctm_rows:
        _, _, _, iso_col, nist_col, pci_col, dpdp_col, gdpr_col, _, _ = row
        if iso_col.strip() not in ("", "-"):
            iso_refs.update(p.strip() for p in iso_col.split(",") if p.strip())
        if nist_col.strip() not in ("", "-"):
            nist_refs.update(p.strip() for p in nist_col.split(",") if p.strip())
        if pci_col.strip() not in ("", "-"):
            pci_refs.update(re.sub(r"^Req\s+", "", p.strip()) for p in pci_col.split(",") if p.strip())
        if dpdp_col.strip() not in ("", "-"):
            dpdp_controls += 1
        if gdpr_col.strip() not in ("", "-"):
            gdpr_controls += 1

    return {
        "total_controls": len(ctm_rows),
        "unique_iso_27001_annex_a": sorted(iso_refs),
        "iso_27001_annex_a_count": len(iso_refs),
        "iso_27001_annex_a_pct": round((len(iso_refs) / ISO_ANNEX_A_TOTAL) * 100, 1),
        "unique_nist_csf_2_0": sorted(nist_refs),
        "nist_csf_2_0_count": len(nist_refs),
        "unique_pci_dss_4_0_1": sorted(pci_refs),
        "pci_dss_count": len(pci_refs),
        "dpdp_mapped_controls": dpdp_controls,
        "gdpr_mapped_controls": gdpr_controls,
    }


def render_coverage_report(cov: dict[str, Any]) -> str:
    lines = [
        "# PolicyForge Framework Mapping Coverage Report",
        "",
        "> **Scope notice:** This report measures illustrative policy-to-framework citation coverage across the FinNexus Solutions demonstration suite. It is not a compliance attestation or audit opinion.",
        "",
        f"- **Authored policy controls:** {cov['total_controls']}",
        f"- **Unique ISO/IEC 27001:2022 Annex A controls cited:** {cov['iso_27001_annex_a_count']} / {ISO_ANNEX_A_TOTAL} ({cov['iso_27001_annex_a_pct']}% — physical/environmental and some SDLC controls are outside this eight-policy core set)",
        f"- **Unique NIST CSF 2.0 subcategories cited:** {cov['nist_csf_2_0_count']}",
        f"- **Unique PCI DSS v4.0.1 requirement references cited:** {cov['pci_dss_count']}",
        f"- **Policy controls with India DPDP Act 2023 / Rules 2025 references:** {cov['dpdp_mapped_controls']} / {cov['total_controls']}",
        f"- **Policy controls with GDPR references:** {cov['gdpr_mapped_controls']} / {cov['total_controls']}",
        "",
        "## Cited ISO/IEC 27001:2022 Annex A Controls",
        "",
        ", ".join(f"`{c}`" for c in cov["unique_iso_27001_annex_a"]),
        "",
        "## Cited NIST CSF 2.0 Subcategories",
        "",
        ", ".join(f"`{c}`" for c in cov["unique_nist_csf_2_0"]),
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    cov = compute_coverage(args.root)
    report = render_coverage_report(cov)
    if args.write:
        (args.root / "mapping/coverage_report.md").write_text(report, encoding="utf-8", newline="\n")
    print(f"Computed coverage: {cov['iso_27001_annex_a_count']}/{ISO_ANNEX_A_TOTAL} ISO 27001 Annex A, {cov['nist_csf_2_0_count']} NIST CSF 2.0 subcategories.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
