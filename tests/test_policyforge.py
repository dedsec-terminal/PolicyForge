import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from coverage_analyzer import compute_coverage, render_coverage_report
from md_to_csv import clean_cell, extract_tables, split_md_row
from validate_ctm import validate_repo


class PolicyForgeValidationTests(unittest.TestCase):
    def _copy_repo(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dest = Path(tmp.name) / "pf"
        for sub in ("policies", "mapping", "register"):
            shutil.copytree(ROOT / sub, dest / sub)
        return dest

    def test_real_repo_passes_ctm_and_csv_checks(self):
        res = validate_repo(ROOT, check_csv_drift=True)
        self.assertTrue(res["valid"], res["errors"])
        self.assertEqual(res["total_controls"], 83)

    def test_escaped_pipes_and_dash_cells_survive_and_ragged_rows_raise(self):
        cells = split_md_row("| AM-01 | access-management | Least privilege \\| no wildcards |")
        self.assertEqual(cells, ["AM-01", "access-management", "Least privilege | no wildcards"])
        md = "| A | B |\n| :--- | :--- |\n| --- | value |\n"
        self.assertEqual(len(extract_tables(md)), 2)
        with self.assertRaises(ValueError):
            extract_tables("| A | B |\n| :--- | :--- |\n| only-one-cell |\n")

    def test_missing_duplicate_or_misassigned_control_is_caught(self):
        dest = self._copy_repo()
        ctm = dest / "mapping/control-traceability-matrix.md"
        text = ctm.read_text(encoding="utf-8")

        ctm.write_text(text.replace("| AM-02 | access-management |", "| AM-02 | acceptable-use |"), encoding="utf-8")
        res = validate_repo(dest, check_csv_drift=False)
        self.assertFalse(res["valid"])
        self.assertTrue(any("AM-02" in e for e in res["errors"]))

        ctm.write_text(text.replace("| AM-02 | access-management |", "| AM-01 | access-management |"), encoding="utf-8")
        res2 = validate_repo(dest, check_csv_drift=False)
        self.assertFalse(res2["valid"])
        self.assertTrue(any("Duplicate" in e and "AM-01" in e for e in res2["errors"]))

    def test_pa10_cannot_be_confirmed_without_review_decision_record(self):
        dest = self._copy_repo()
        ctm = dest / "mapping/control-traceability-matrix.md"
        text = ctm.read_text(encoding="utf-8")
        ctm.write_text(text.replace("Review Required |", "Confirmed |"), encoding="utf-8")
        res = validate_repo(dest, check_csv_drift=False)
        self.assertFalse(res["valid"])
        self.assertTrue(any("PA-10" in e for e in res["errors"]))

        (dest / "register/review-decisions.json").write_text(
            json.dumps([{
                "control_id": "PA-10",
                "reviewer": "DPO Simulator",
                "date": "2026-11-26",
                "rationale": "Fictional on-prem k-anonymity range check approved.",
                "evidence_ref": "SIM-DPO-01",
            }]),
            encoding="utf-8",
        )
        res_ok = validate_repo(dest, check_csv_drift=False)
        self.assertFalse(any("PA-10" in e for e in res_ok["errors"]))

    def test_coverage_counts_are_deterministic(self):
        cov = compute_coverage(ROOT)
        self.assertEqual(cov["total_controls"], 83)
        self.assertGreater(cov["iso_27001_annex_a_count"], 25)
        self.assertGreater(cov["nist_csf_2_0_count"], 15)
        self.assertEqual(cov["pci_dss_count"], 48)
        expected_report = render_coverage_report(cov)
        actual_report = (ROOT / "mapping/coverage_report.md").read_text(encoding="utf-8")
        self.assertEqual(actual_report, expected_report)

    def test_rejects_non_csf2_categories_missing_tables_and_unapproved_corrected_pa10(self):
        dest = self._copy_repo()
        ctm = dest / "mapping/control-traceability-matrix.md"
        text = ctm.read_text(encoding="utf-8")

        ctm.write_text(text.replace("| PR.PS-01 |", "| PR.IP-01 |"), encoding="utf-8")
        res_csf = validate_repo(dest, check_csv_drift=False)
        self.assertFalse(res_csf["valid"])
        self.assertTrue(any("PR.IP-01" in e for e in res_csf["errors"]))

        ctm.write_text(text.replace("Review Required |", "Corrected |"), encoding="utf-8")
        res_corr = validate_repo(dest, check_csv_drift=False)
        self.assertFalse(res_corr["valid"])
        self.assertTrue(any("PA-10" in e for e in res_corr["errors"]))

        ctm.write_text(text.split("## Summary Statistics")[0], encoding="utf-8")
        res_no_sum = validate_repo(dest, check_csv_drift=False)
        self.assertFalse(res_no_sum["valid"])
        self.assertTrue(any("Summary Statistics" in e for e in res_no_sum["errors"]))

        ctm.write_text(text.replace("A.5.15", "A.99.999").replace("PR.AA-01", "PR.AA-99"), encoding="utf-8")
        res_fake = validate_repo(dest, check_csv_drift=False)
        self.assertFalse(res_fake["valid"])
        self.assertTrue(any("A.99.999" in e for e in res_fake["errors"]))
        self.assertTrue(any("PR.AA-99" in e for e in res_fake["errors"]))

        ctm.write_text(text.replace("Review Required |", "Confirmed |"), encoding="utf-8")
        (dest / "register/review-decisions.json").write_text(
            json.dumps([{"control_id": "PA-10", "reviewer": None, "date": False, "rationale": {}, "evidence_ref": []}]),
            encoding="utf-8",
        )
        res_null = validate_repo(dest, check_csv_drift=False)
        self.assertFalse(res_null["valid"])
        self.assertTrue(any("PA-10" in e for e in res_null["errors"]))

        self.assertEqual(clean_cell("`A` and `B`"), "`A` and `B`")
        self.assertEqual(clean_cell("`AM-01`"), "AM-01")


if __name__ == "__main__":
    unittest.main()
