"""Cross-artifact Control Traceability Matrix validator for PolicyForge."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from md_to_csv import export_markdown_table, extract_tables

POLICY_FILES: dict[str, str] = {
    "AM": "access-management",
    "AU": "acceptable-use",
    "DC": "data-classification-handling",
    "IR": "incident-response",
    "VR": "vendor-third-party-risk",
    "PA": "password-authentication",
    "AS": "asset-management",
    "BC": "business-continuity-backup",
}

ALLOWED_STATUSES = {"Confirmed", "Corrected", "Review Required"}
# Exact ISO/IEC 27001:2022 Annex A 93-control catalog (37 + 8 + 14 + 34 = 93)
ISO_ANNEX_A_CONTROLS: set[str] = (
    {f"A.5.{n}" for n in range(1, 38)}
    | {f"A.6.{n}" for n in range(1, 9)}
    | {f"A.7.{n}" for n in range(1, 15)}
    | {f"A.8.{n}" for n in range(1, 35)}
)
# Exact NIST CSF 2.0 (CSWP 29) 106-subcategory catalog (31 + 21 + 22 + 11 + 13 + 8 = 106)
NIST_CSF2_SUBCATEGORIES: set[str] = (
    {f"GV.OC-{n:02d}" for n in range(1, 6)}
    | {f"GV.RM-{n:02d}" for n in range(1, 8)}
    | {f"GV.RR-{n:02d}" for n in range(1, 5)}
    | {f"GV.PO-{n:02d}" for n in range(1, 3)}
    | {f"GV.OV-{n:02d}" for n in range(1, 4)}
    | {f"GV.SC-{n:02d}" for n in range(1, 11)}
    | {f"ID.AM-{n:02d}" for n in (1, 2, 3, 4, 5, 7, 8)}
    | {f"ID.RA-{n:02d}" for n in range(1, 11)}
    | {f"ID.IM-{n:02d}" for n in range(1, 5)}
    | {f"PR.AA-{n:02d}" for n in range(1, 7)}
    | {f"PR.AT-{n:02d}" for n in range(1, 3)}
    | {f"PR.DS-{n:02d}" for n in (1, 2, 10, 11)}
    | {f"PR.PS-{n:02d}" for n in range(1, 7)}
    | {f"PR.IR-{n:02d}" for n in range(1, 5)}
    | {f"DE.CM-{n:02d}" for n in (1, 2, 3, 6, 9)}
    | {f"DE.AE-{n:02d}" for n in (2, 3, 4, 6, 7, 8)}
    | {f"RS.MA-{n:02d}" for n in range(1, 6)}
    | {f"RS.AN-{n:02d}" for n in (3, 6, 7, 8)}
    | {f"RS.CO-{n:02d}" for n in (2, 3)}
    | {f"RS.MI-{n:02d}" for n in (1, 2)}
    | {f"RC.RP-{n:02d}" for n in range(1, 7)}
    | {f"RC.CO-{n:02d}" for n in (3, 4)}
)
CONTROL_ID_RE = re.compile(r"^([A-Z]{2})-(\d{2})$")
ISO_REF_RE = re.compile(r"^A\.\d+\.\d+$")
NIST_REF_RE = re.compile(r"^[A-Z]{2}\.[A-Z]{2}-\d{2}$")
PCI_REF_RE = re.compile(r"^(?:Req\s+)?\d+(?:\.\d+)*(?:[-\u2013]\d+(?:\.\d+)*)?$")


def load_policy_controls(policies_dir: Path) -> dict[str, set[str]]:
    """Extract declared ### XX-NN control headings from each authoritative policy Markdown file."""
    by_slug: dict[str, set[str]] = {}
    for prefix, slug in POLICY_FILES.items():
        path = policies_dir / f"{slug}.md"
        if not path.is_file():
            raise FileNotFoundError(f"Missing policy file: {path}")
        ids = set(re.findall(r"^###\s+([A-Z]{2}-\d{2})\b", path.read_text(encoding="utf-8"), re.M))
        by_slug[slug] = ids
    return by_slug


def validate_repo(root: Path = ROOT, check_csv_drift: bool = True) -> dict[str, Any]:
    """Validate policy-to-CTM traceability, summary stats, framework formats, audit report, and CSV drift."""
    errors: list[str] = []
    ctm_path = root / "mapping/control-traceability-matrix.md"
    audit_path = root / "mapping/ctm_audit_report.md"
    decisions_path = root / "register/review-decisions.json"

    policy_controls = load_policy_controls(root / "policies")
    all_policy_ids = {cid for ids in policy_controls.values() for cid in ids}

    ctm_rows = extract_tables(
        ctm_path.read_text(encoding="utf-8"),
        target_header="Control ID | Policy / Control | Objective",
    )
    if len(ctm_rows) < 2:
        errors.append("Control Traceability Matrix table is missing or empty.")
        return {"valid": False, "total_controls": 0, "computed_stats": {}, "errors": errors}
    header, data_rows = ctm_rows[0], ctm_rows[1:]
    if len(header) != 10:
        errors.append(f"Expected 10 columns in CTM, found {len(header)}")

    seen_ids: set[str] = set()
    computed_stats: dict[str, dict[str, int]] = {
        prefix: {"controls": 0, "pci": 0, "dpdp": 0, "gdpr": 0, "review": 0}
        for prefix in POLICY_FILES
    }
    matrix_by_id: dict[str, dict[str, str]] = {}

    for row in data_rows:
        cid, policy_slug, objective, iso_ref, nist_ref, pci_ref, dpdp_ref, gdpr_ref, rationale, status = row
        m = CONTROL_ID_RE.match(cid)
        if not m:
            errors.append(f"Invalid control ID format: {cid!r}")
            continue
        prefix = m.group(1)
        if prefix not in POLICY_FILES:
            errors.append(f"Unknown policy prefix on {cid}")
            continue
        if cid in seen_ids:
            errors.append(f"Duplicate control ID in CTM: {cid}")
        seen_ids.add(cid)

        expected_slug = POLICY_FILES[prefix]
        if policy_slug != expected_slug:
            errors.append(f"Control {cid} assigned to policy {policy_slug!r}, expected {expected_slug!r}")
        if cid not in policy_controls.get(expected_slug, set()):
            errors.append(f"Control {cid} is in CTM but missing from policies/{expected_slug}.md")
        if not objective.strip():
            errors.append(f"Control {cid} has empty Objective")
        if status not in ALLOWED_STATUSES:
            errors.append(f"Control {cid} has invalid Status {status!r}")

        has_citation = any(val.strip() not in ("", "-") for val in (iso_ref, nist_ref, pci_ref, dpdp_ref, gdpr_ref))
        if not has_citation:
            errors.append(f"Control {cid} lacks any framework citation")
        if iso_ref.strip() not in ("", "-"):
            for part in [p.strip() for p in iso_ref.split(",")]:
                if not ISO_REF_RE.match(part) or part not in ISO_ANNEX_A_CONTROLS:
                    errors.append(f"Control {cid} has invalid ISO 27001:2022 Annex A reference {part!r}")
        if nist_ref.strip() not in ("", "-"):
            for part in [p.strip() for p in nist_ref.split(",")]:
                if not NIST_REF_RE.match(part) or part not in NIST_CSF2_SUBCATEGORIES:
                    errors.append(f"Control {cid} cites non-NIST CSF 2.0 subcategory {part!r}")
        if pci_ref.strip() not in ("", "-"):
            for part in [p.strip() for p in pci_ref.split(",")]:
                if not PCI_REF_RE.match(part):
                    errors.append(f"Control {cid} has malformed PCI DSS reference {part!r}")

        st = computed_stats[prefix]
        st["controls"] += 1
        if pci_ref.strip() not in ("", "-"):
            st["pci"] += 1
        if dpdp_ref.strip() not in ("", "-"):
            st["dpdp"] += 1
        if gdpr_ref.strip() not in ("", "-"):
            st["gdpr"] += 1
        if status == "Review Required":
            st["review"] += 1

        matrix_by_id[cid] = {"policy": policy_slug, "status": status, "rationale": rationale}

    missing_from_ctm = sorted(all_policy_ids - seen_ids)
    if missing_from_ctm:
        errors.append(f"Policy control(s) missing from CTM: {', '.join(missing_from_ctm)}")

    # Verify declared Summary Statistics match computed matrix counts
    summary_rows = extract_tables(ctm_path.read_text(encoding="utf-8"), target_header="Policy | Controls Mapped")
    if len(summary_rows) < 2:
        errors.append("Summary Statistics table is missing or empty.")
    else:
        seen_summary_prefixes: set[str] = set()
        saw_total = False
        for srow in summary_rows[1:]:
            label = srow[0]
            try:
                declared = [int(x) for x in srow[1:]]
            except ValueError:
                errors.append(f"Non-integer value in Summary Statistics row for {label!r}")
                continue
            if label.upper() == "TOTAL":
                saw_total = True
                tot = {
                    "controls": sum(v["controls"] for v in computed_stats.values()),
                    "pci": sum(v["pci"] for v in computed_stats.values()),
                    "dpdp": sum(v["dpdp"] for v in computed_stats.values()),
                    "gdpr": sum(v["gdpr"] for v in computed_stats.values()),
                    "review": sum(v["review"] for v in computed_stats.values()),
                }
                actual = [tot["controls"], tot["pci"], tot["dpdp"], tot["gdpr"], tot["review"]]
                if declared != actual:
                    errors.append(f"Summary TOTAL mismatch: declared {declared} != actual {actual}")
            else:
                prefix = label.split("-")[0].strip()
                if prefix in computed_stats:
                    seen_summary_prefixes.add(prefix)
                    st = computed_stats[prefix]
                    actual = [st["controls"], st["pci"], st["dpdp"], st["gdpr"], st["review"]]
                    if declared != actual:
                        errors.append(f"Summary mismatch for {prefix}: declared {declared} != actual {actual}")
        missing_summary = sorted(set(POLICY_FILES) - seen_summary_prefixes)
        if missing_summary:
            errors.append(f"Summary Statistics missing policy row(s): {', '.join(missing_summary)}")
        if not saw_total:
            errors.append("Summary Statistics table is missing TOTAL row.")

    # Verify audit report findings trace to CTM and require review-decision record to close open findings
    audit_rows = extract_tables(audit_path.read_text(encoding="utf-8"), target_header="ID | Control | Criterion")
    if len(audit_rows) < 2:
        errors.append("Audit findings table in ctm_audit_report.md is missing or empty.")
    decisions: dict[str, dict[str, str]] = {}
    if decisions_path.is_file():
        decisions = {d["control_id"]: d for d in json.loads(decisions_path.read_text(encoding="utf-8"))}

    for arow in audit_rows[1:]:
        fid = arow[0].strip()
        fstatus = arow[-1].strip()
        if fid not in matrix_by_id:
            errors.append(f"Audit report finding {fid} does not exist in CTM")
            continue
        if (fstatus == "Review Required" or fid == "PA-10") and matrix_by_id[fid]["status"] in ("Confirmed", "Corrected"):
            dec = decisions.get(fid)
            if not dec or not all(
                isinstance(dec.get(k), str) and dec.get(k, "").strip()
                for k in ("reviewer", "date", "rationale", "evidence_ref")
            ):
                errors.append(
                    f"Control {fid} requires a complete review decision record in review-decisions.json before moving to {matrix_by_id[fid]['status']}."
                )

    if check_csv_drift:
        csv_ok = export_markdown_table(
            ctm_path,
            root / "mapping/control-traceability-matrix.csv",
            target_header="Control ID | Policy / Control | Objective",
            check_only=True,
        )
        if not csv_ok:
            errors.append("mapping/control-traceability-matrix.csv is out of sync with control-traceability-matrix.md")

    return {
        "valid": not errors,
        "total_controls": len(seen_ids),
        "computed_stats": computed_stats,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--no-csv-check", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = validate_repo(args.root, check_csv_drift=not args.no_csv_check)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        if report["valid"]:
            print(f"OK: PolicyForge CTM validated ({report['total_controls']} controls).")
        else:
            for err in report["errors"]:
                print(f"[ERROR] {err}")
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
