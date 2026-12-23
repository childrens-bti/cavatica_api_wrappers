"""make_cellranger_options: options rows from synthetic manifests."""

import sys
import tempfile
import unittest
from pathlib import Path

import click
from click.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import make_cellranger_options as script

APP = "division/project/cellranger-count/1"
REFS = {"transcriptome": "refdata-gex-GRCh38-2024-A", "probe_set": "probes.csv",
        "feature_reference": "features.csv", "vdj_reference": "refdata-vdj"}


def fastqs(prefix):
    return [f"{prefix}_S1_L001_R1_001.fastq.gz", f"{prefix}_S1_L001_R2_001.fastq.gz"]


def rows(strategy, baid, pool, prefix, feature_type="", probe_barcode_id=""):
    return [{"Bioassay_ID": baid, "experimental_strategy": strategy, "library_pool_id": pool,
             "file_name": f, "feature_type": feature_type, "probe_barcode_id": probe_barcode_id}
            for f in fastqs(prefix)]


def options(manifest, refs=REFS, pools=()):
    return script.make_options(manifest, APP, "itt-1001", refs, pools)


class TestMakeOptions(unittest.TestCase):
    def test_gex(self):
        (row,) = options(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1", "gex"))
        self.assertEqual(row["libraries"], "gex:LIB1=BA_AAAAAAAA")
        self.assertEqual(row["fastqs"], ",".join(fastqs("LIB1")))
        self.assertEqual(row["transcriptome"], REFS["transcriptome"])
        self.assertEqual((row["samples"], row["vdj_reference"], row["probe_set"]), ("", "", ""))
        self.assertEqual((row["app"], row["output_basename"]), (APP, "itt-1001"))

    def test_gex_topup(self):
        (row,) = options(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1")
                         + rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1_TOPUP"))
        self.assertEqual(row["libraries"], "gex:LIB1=BA_AAAAAAAA,gex:LIB1_TOPUP=BA_AAAAAAAA")

    def test_cite_vdj(self):
        (row,) = options(rows("scTCR-Seq", "BA_BBBBBBBB", "W1", "W1_TCR", "vdj")
                         + rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_ADT", "ab")
                         + rows("scBCR-Seq", "BA_CCCCCCCC", "W1", "W1_BCR", "vdj")
                         + rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_GEX", "gex"))
        self.assertEqual(row["libraries"], "gex:W1_GEX=BA_AAAAAAAA,ab:W1_ADT=BA_AAAAAAAA,"
                         "vdj_t:W1_TCR=BA_BBBBBBBB,vdj_b:W1_BCR=BA_CCCCCCCC")
        self.assertEqual(row["feature_reference"], REFS["feature_reference"])
        self.assertEqual(row["vdj_reference"], REFS["vdj_reference"])

    def test_vdj_only(self):
        (row,) = options(rows("scTCR-Seq", "BA_BBBBBBBB", "W1", "W1_TCR", "vdj"))
        self.assertEqual(row["libraries"], "vdj_t:W1_TCR=BA_BBBBBBBB")
        self.assertEqual(row["transcriptome"], "")

    def test_one_row_per_pool(self):
        result = options(rows("scRNA-Seq", "BA_AAAAAAAA", "W2", "LIB2")
                         + rows("scRNA-Seq", "BA_BBBBBBBB", "W1", "LIB1"))
        self.assertEqual([r["libraries"] for r in result],
                         ["gex:LIB1=BA_BBBBBBBB", "gex:LIB2=BA_AAAAAAAA"])
        (only,) = options(rows("scRNA-Seq", "BA_AAAAAAAA", "W2", "LIB2")
                          + rows("scRNA-Seq", "BA_BBBBBBBB", "W1", "LIB1"), pools=("W2",))
        self.assertEqual(only["libraries"], "gex:LIB2=BA_AAAAAAAA")

    def test_flex(self):
        # A pooled FASTQ is listed once per sample/probe barcode.
        (row,) = options(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "gex", "BC001")
                         + rows(script.FLEX, "BA_BBBBBBBB", "P1", "POOL1", "gex", "BC003")
                         + rows(script.FLEX, "BA_BBBBBBBB", "P1", "POOL1", "gex", "BC002"))
        self.assertEqual(row["libraries"], "gex:POOL1")
        self.assertEqual(row["samples"], "BA_AAAAAAAA=BC001,BA_BBBBBBBB=BC002|BC003")
        self.assertEqual(row["fastqs"], ",".join(fastqs("POOL1")))
        self.assertEqual(row["probe_set"], REFS["probe_set"])

    def test_flex_ab_paired(self):
        (row,) = options(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "gex", "BC001")
                         + rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1_ADT", "ab", "AB001")
                         + rows(script.FLEX, "BA_BBBBBBBB", "P1", "POOL1", "gex", "BC002")
                         + rows(script.FLEX, "BA_BBBBBBBB", "P1", "POOL1_ADT", "ab", "AB002"))
        self.assertEqual(row["libraries"], "gex:POOL1,ab:POOL1_ADT")
        self.assertEqual(row["samples"], "BA_AAAAAAAA=BC001+AB001,BA_BBBBBBBB=BC002+AB002")

    def test_flex_ab_ambiguous_pairs(self):
        # A sample with two GEX barcodes: Cell Ranger pairs them itself.
        (row,) = options(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "gex", "BC001")
                         + rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "gex", "BC002")
                         + rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1_ADT", "ab", "AB001"))
        self.assertEqual(row["samples"], "BA_AAAAAAAA=BC001|BC002")

    def test_other_strategies_ignored(self):
        (row,) = options(rows("RNA-Seq", "BA_ZZZZZZZZ", "", "RNA1")
                         + rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1"))
        self.assertEqual(row["libraries"], "gex:LIB1=BA_AAAAAAAA")

    def assert_rejected(self, manifest, text, refs=REFS):
        with self.assertRaises(click.ClickException) as ctx:
            options(manifest, refs=refs)
        self.assertIn(text, ctx.exception.message)

    def test_rejected(self):
        self.assert_rejected(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "gex", "BC001")
                             + rows("scTCR-Seq", "BA_BBBBBBBB", "P1", "W1_TCR"), "mixes")
        self.assert_rejected(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1")
                             + rows("scRNA-Seq", "BA_BBBBBBBB", "W1", "LIB1_TOPUP"), "several Bioassay_IDs")
        self.assert_rejected(rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_GEX", "gex")
                             + rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_GEX", "ab"), "listed as both")
        self.assert_rejected(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "gex"), "no probe_barcode_id")
        self.assert_rejected(rows("scRNA-Seq", "BA_AAAAAAAA", "", "LIB1"), "has no library_pool_id")
        bad_name = rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1")
        bad_name[0]["file_name"] = "LIB1_R1.fastq.gz"
        self.assert_rejected(bad_name, "10x/bcl2fastq pattern")
        self.assert_rejected(rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_ADT", "ab"), "no GEX library")
        self.assert_rejected(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1"), "needs --transcriptome",
                             refs={**REFS, "transcriptome": ""})
        self.assert_rejected(rows("RNA-Seq", "BA_ZZZZZZZZ", "", "RNA1"), "no 10x single-cell rows")
        with self.assertRaises(click.ClickException):
            options(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1"), pools=("W9",))


class TestCommand(unittest.TestCase):
    def test_writes_tsv(self):
        manifest = rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1", "gex")
        header = list(manifest[0])
        text = "\t".join(header) + "\n" + "".join(
            "\t".join(r[c] for c in header) + "\n" for r in manifest)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "manifest.tsv")
            path.write_text(text)
            result = CliRunner().invoke(script.make_cellranger_options, [
                "--manifest", str(path), "--app", APP, "--output-basename", "itt-1001",
                "--transcriptome", REFS["transcriptome"], "--demo"])
        self.assertEqual(result.exit_code, 0, result.output)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "app\toutput_basename\tlibraries\tfastqs\ttranscriptome")
        self.assertEqual(lines[1].split("\t")[2], "gex:LIB1=BA_AAAAAAAA")

    def test_baid_in_basename_rejected(self):
        result = CliRunner().invoke(script.make_cellranger_options, [
            "--manifest", "x.tsv", "--app", APP, "--output-basename", "itt-1001_BA_AAAAAAAA", "--demo"])
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("must not contain a Bioassay ID", result.output)


if __name__ == "__main__":
    unittest.main()
