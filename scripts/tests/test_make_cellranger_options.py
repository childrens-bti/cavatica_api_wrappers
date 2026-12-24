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
REFS = {"transcriptome": "refdata-gex-GRCh38-2024-A",
        "feature_reference": "features.csv", "vdj_reference": "refdata-vdj"}
PROBES = "Chromium_Human_Transcriptome_Probe_Set_v1.1.0_GRCh38-2024-A"


def fastqs(prefix):
    return [f"{prefix}_S1_L001_R1_001.fastq.gz", f"{prefix}_S1_L001_R2_001.fastq.gz"]


def rows(strategy, baid, pool, prefix, library_type="GEX", probe_barcode_id="", **extra):
    probe_set = PROBES if strategy == script.FLEX else ""
    return [{"Bioassay_ID": baid, "experimental_strategy": strategy, "library_pool_id": pool,
             "file_name": f, "file_format": "FASTQ", "library_type": library_type,
             "probe_barcode_id": probe_barcode_id, "probe_set": probe_set, **extra}
            for f in fastqs(prefix)]


def options(manifest, refs=REFS, pools=()):
    return script.make_options(manifest, APP, "itt-1001", refs, pools)


class TestMakeOptions(unittest.TestCase):
    def test_gex(self):
        (row,) = options(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1", "GEX"))
        self.assertEqual(row["libraries"], "gex:LIB1=BA_AAAAAAAA")
        self.assertEqual(row["fastqs"], ",".join(fastqs("LIB1")))
        self.assertEqual(row["transcriptome"], REFS["transcriptome"])
        self.assertEqual((row["samples"], row["vdj_reference"], row["probe_set"]), ("", "", ""))
        self.assertEqual((row["app"], row["output_basename"], row["task_label"]), (APP, "itt-1001", "W1"))

    def test_gex_topup(self):
        (row,) = options(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1")
                         + rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1_TOPUP"))
        self.assertEqual(row["libraries"], "gex:LIB1=BA_AAAAAAAA,gex:LIB1_TOPUP=BA_AAAAAAAA")

    def test_cite_vdj(self):
        (row,) = options(rows("scTCR-Seq", "BA_BBBBBBBB", "W1", "W1_TCR", "VDJ-T")
                         + rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_ADT", "ADT")
                         + rows("scBCR-Seq", "BA_CCCCCCCC", "W1", "W1_BCR", "VDJ-B")
                         + rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_GEX", "GEX"))
        self.assertEqual(row["libraries"], "gex:W1_GEX=BA_AAAAAAAA,ab:W1_ADT=BA_AAAAAAAA,"
                         "vdj_t:W1_TCR=BA_BBBBBBBB,vdj_b:W1_BCR=BA_CCCCCCCC")
        self.assertEqual(row["feature_reference"], REFS["feature_reference"])
        self.assertEqual(row["vdj_reference"], REFS["vdj_reference"])

    def test_vdj_only(self):
        (row,) = options(rows("scTCR-Seq", "BA_BBBBBBBB", "W1", "W1_TCR", "VDJ-T"))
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
        (row,) = options(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "GEX", "BC001")
                         + rows(script.FLEX, "BA_BBBBBBBB", "P1", "POOL1", "GEX", "BC003")
                         + rows(script.FLEX, "BA_BBBBBBBB", "P1", "POOL1", "GEX", "BC002"))
        self.assertEqual(row["libraries"], "gex:POOL1")
        self.assertEqual(row["samples"], "BA_AAAAAAAA=BC001,BA_BBBBBBBB=BC002|BC003")
        self.assertEqual(row["fastqs"], ",".join(fastqs("POOL1")))
        self.assertEqual(row["probe_set"], f"{PROBES}.csv")

    def test_flex_ab_paired(self):
        (row,) = options(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "GEX", "BC001")
                         + rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1_ADT", "ADT", "AB001")
                         + rows(script.FLEX, "BA_BBBBBBBB", "P1", "POOL1", "GEX", "BC002")
                         + rows(script.FLEX, "BA_BBBBBBBB", "P1", "POOL1_ADT", "ADT", "AB002"))
        self.assertEqual(row["libraries"], "gex:POOL1,ab:POOL1_ADT")
        self.assertEqual(row["samples"], "BA_AAAAAAAA=BC001+AB001,BA_BBBBBBBB=BC002+AB002")

    def test_flex_ab_several_barcodes_paired_by_number(self):
        (row,) = options(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "GEX", "BC002")
                         + rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "GEX", "BC001")
                         + rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1_ADT", "ADT", "AB001")
                         + rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1_ADT", "ADT", "AB002"))
        self.assertEqual(row["samples"], "BA_AAAAAAAA=BC001+AB001|BC002+AB002")

    def test_flex_barcodes_cell_ranger_would_refuse(self):
        def flex(baid, prefix, lib, barcode):
            return rows(script.FLEX, baid, "P1", prefix, lib, barcode)
        gex_a = flex("BA_AAAAAAAA", "POOL1", "GEX", "BC001")
        cases = [
            # The manifest doesn't say which antibody barcode goes with which GEX one.
            (gex_a + flex("BA_AAAAAAAA", "POOL1", "GEX", "BC002") + flex("BA_AAAAAAAA", "POOL1_ADT", "ADT", "AB001"),
             "can't tell which antibody barcode"),
            (gex_a + flex("BA_AAAAAAAA", "POOL1", "GEX", "BC002")
             + flex("BA_AAAAAAAA", "POOL1_ADT", "ADT", "AB001") + flex("BA_AAAAAAAA", "POOL1_ADT", "ADT", "AB003"),
             "can't tell which antibody barcode"),
            # A sample without antibody staining in a Flex + antibody pool
            (gex_a + flex("BA_AAAAAAAA", "POOL1_ADT", "ADT", "AB001") + flex("BA_BBBBBBBB", "POOL1", "GEX", "BC002"),
             "has no antibody probe barcode"),
            # Barcodes Cell Ranger doesn't accept, or on the wrong kind of row
            (flex("BA_AAAAAAAA", "POOL1", "GEX", "BC001+AB001"), "must be one GEX probe barcode"),
            (flex("BA_AAAAAAAA", "POOL1", "GEX", "BC 001"), "must be one GEX probe barcode"),
            (flex("BA_AAAAAAAA", "POOL1", "GEX", "AB001"), "must be one GEX probe barcode"),
            (gex_a + flex("BA_AAAAAAAA", "POOL1_ADT", "ADT", "BC009"), "must be an antibody barcode"),
            # One barcode for two samples
            (gex_a + flex("BA_BBBBBBBB", "POOL1", "GEX", "BC001"), "given for both"),
            # Flex v2 barcodes can't be paired with antibody barcodes
            (flex("BA_AAAAAAAA", "POOL1", "GEX", "A-A01") + flex("BA_AAAAAAAA", "POOL1_ADT", "ADT", "AB001"),
             "can't pair Flex v2"),
        ]
        for manifest, text in cases:
            with self.subTest(text=text), self.assertRaises(click.ClickException) as ctx:
                options(manifest)
            self.assertIn(text, ctx.exception.message)

    def test_flex_v2_barcodes_without_antibody(self):
        (row,) = options(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "GEX", "A-A01")
                         + rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "GEX", "A-A02"))
        self.assertEqual(row["samples"], "BA_AAAAAAAA=A-A01|A-A02")

    def test_flex_topup_and_custom_probe_set(self):
        custom = f"{PROBES}_custom_v1.csv"
        (row,) = options(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "GEX", "bc001", probe_set=custom)
                         + rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1_TOPUP", "GEX", "bc001", probe_set=custom))
        self.assertEqual(row["libraries"], "gex:POOL1,gex:POOL1_TOPUP")
        self.assertEqual(row["samples"], "BA_AAAAAAAA=BC001")
        self.assertEqual(row["probe_set"], custom)

    def test_non_fastq_rows_ignored(self):
        bam = rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1")[:1]
        bam[0].update(file_name="LIB1_possorted_genome_bam.bam", file_format="BAM")
        (row,) = options(bam + rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1"))
        self.assertEqual(row["fastqs"], ",".join(fastqs("LIB1")))

    def test_other_strategies_ignored(self):
        (row,) = options(rows("RNA-Seq", "BA_ZZZZZZZZ", "", "RNA1")
                         + rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1"))
        self.assertEqual(row["libraries"], "gex:LIB1=BA_AAAAAAAA")

    def assert_rejected(self, manifest, text, refs=REFS):
        with self.assertRaises(click.ClickException) as ctx:
            options(manifest, refs=refs)
        self.assertIn(text, ctx.exception.message)

    def test_rejected(self):
        self.assert_rejected(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "GEX", "BC001")
                             + rows("scTCR-Seq", "BA_BBBBBBBB", "P1", "W1_TCR", "VDJ-T"), "mixes")
        self.assert_rejected(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1")
                             + rows("scRNA-Seq", "BA_BBBBBBBB", "W1", "LIB1_TOPUP"), "several Bioassay_IDs")
        self.assert_rejected(rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_GEX", "GEX")
                             + rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_GEX", "ADT"), "listed as both")
        self.assert_rejected(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "GEX"), "no probe_barcode_id")
        # The app's Bioassay rules across a GEM well's libraries
        self.assert_rejected(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "W1_GEX", "GEX")
                             + rows("CITE-Seq", "BA_BBBBBBBB", "W1", "W1_ADT", "ADT"), "give both experimental_strategy CITE-Seq")
        self.assert_rejected(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "W1_GEX", "GEX")
                             + rows("scTCR-Seq", "BA_AAAAAAAA", "W1", "W1_TCR", "VDJ-T"), "has the GEX Bioassay_ID")
        self.assert_rejected(rows("scTCR-Seq", "BA_BBBBBBBB", "W1", "W1_TCR", "VDJ-T")
                             + rows("scBCR-Seq", "BA_BBBBBBBB", "W1", "W1_BCR", "VDJ-B"), "share the Bioassay_ID")
        # Two Flex pools that reuse one library_pool_id
        self.assert_rejected(rows(script.FLEX, "BA_AAAAAAAA", "POOL1", "B1POOL", "GEX", "BC001")
                             + rows(script.FLEX, "BA_BBBBBBBB", "POOL1", "B2POOL", "GEX", "BC003"), "reused for two pools")
        self.assert_rejected(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "GEX", "BC001")
                             + rows(script.FLEX, "BA_BBBBBBBB", "P1", "POOL1", "GEX", "BC002", probe_set="other"),
                             "names several probe sets")
        self.assert_rejected(rows(script.FLEX, "BA_AAAAAAAA", "P1", "POOL1", "GEX", "BC001", probe_set=""),
                             "every row needs a probe_set")
        self.assert_rejected(rows("scRNA-Seq", "BA_AAAAAAAA", "", "LIB1"), "has no library_pool_id")
        bad_name = rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1")
        bad_name[0]["file_name"] = "LIB1_R1.fastq.gz"
        self.assert_rejected(bad_name, "10x/bcl2fastq pattern")
        self.assert_rejected(rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_ADT", "ADT"), "no GEX library")
        self.assert_rejected(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1"), "needs --transcriptome",
                             refs={**REFS, "transcriptome": ""})
        self.assert_rejected(rows("RNA-Seq", "BA_ZZZZZZZZ", "", "RNA1"), "no 10x single-cell rows")
        self.assert_rejected(rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_GEX", ""), "library_type '' is not valid")
        self.assert_rejected(rows("CITE-Seq", "BA_AAAAAAAA", "W1", "W1_GEX", "VDJ-T"), "library_type 'VDJ-T' is not valid")
        self.assert_rejected(rows("scRNA-Seq", "BA_AAAAAAAA", "W1_BA_AAAAAAAA", "LIB1"), "library_pool_id must not contain")
        with self.assertRaises(click.ClickException):
            options(rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1"), pools=("W9",))


class TestCommand(unittest.TestCase):
    def test_writes_tsv(self):
        manifest = rows("scRNA-Seq", "BA_AAAAAAAA", "W1", "LIB1", "GEX")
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
        self.assertEqual(lines[0], "app\toutput_basename\ttask_label\tlibraries\tfastqs\ttranscriptome")
        self.assertEqual(lines[1].split("\t")[2:4], ["W1", "gex:LIB1=BA_AAAAAAAA"])

    def test_baid_in_basename_rejected(self):
        result = CliRunner().invoke(script.make_cellranger_options, [
            "--manifest", "x.tsv", "--app", APP, "--output-basename", "itt-1001_BA_AAAAAAAA", "--demo"])
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("must not contain a Bioassay ID", result.output)


if __name__ == "__main__":
    unittest.main()
