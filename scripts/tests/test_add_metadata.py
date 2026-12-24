"""prepare_manifest(): one metadata row per Bioassay_ID, using synthetic manifests."""

import os
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import add_metadata as script


def manifest(text):
    """Read a TSV the way add_metadata does."""
    return pd.read_csv(StringIO(text), sep="\t", keep_default_na=False)


def tsv(*rows):
    return "\n".join("\t".join(map(str, row)) for row in rows) + "\n"


HEADER = (
    "Bioassay_ID", "participant_id", "experimental_strategy", "library_type",
    "feature_type", "chain_type", "probe_barcode_id", "total_reads", "file_name",
)


class TestPrepareManifest(unittest.TestCase):
    def setUp(self):
        # prepare_manifest writes Bioassay_ID_multiple_rows.tsv to the working directory on failure
        self._cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def prepare(self, *rows):
        return script.prepare_manifest(manifest(tsv(HEADER, *rows)))

    def row(self, df, baid):
        rows = df[df["Bioassay_ID"] == baid]
        self.assertEqual(len(rows), 1, df)
        return rows.iloc[0]

    def test_one_row_per_bioassay_is_unchanged(self):
        df = self.prepare(
            ("BA_RNA00001", "P_1", "RNA-Seq", "", "", "", "", 1000, "a_R1.fastq.gz"),
            ("BA_RNA00001", "P_1", "RNA-Seq", "", "", "", "", 1000, "a_R2.fastq.gz"),
        )
        row = self.row(df, "BA_RNA00001")
        self.assertEqual(row["total_reads"], 1000)
        self.assertNotIn("file_name", df.columns)

    def test_cite_seq_gex_and_adt_merge_into_one_row(self):
        df = self.prepare(
            ("BA_CITE0001", "P_1", "CITE-Seq", "GEX", "gex", "", "", 900, "W1_GEX_R1.fastq.gz"),
            ("BA_CITE0001", "P_1", "CITE-Seq", "ADT", "ab", "", "", 100, "W1_ADT_R1.fastq.gz"),
        )
        row = self.row(df, "BA_CITE0001")
        self.assertEqual(row["library_type"], "ADT;GEX")
        self.assertEqual(row["feature_type"], "ab;gex")
        self.assertEqual(row["total_reads"], "100;900")

    def test_flex_sample_barcodes_and_antibody_merge(self):
        df = self.prepare(
            ("BA_FLEX0001", "P_1", "10x Flex GEX", "GEX", "gex", "", "BC001", "", "POOL1_R1.fastq.gz"),
            ("BA_FLEX0001", "P_1", "10x Flex GEX", "GEX", "gex", "", "BC002", "", "POOL1_R1.fastq.gz"),
            ("BA_FLEX0001", "P_1", "10x Flex GEX", "ADT", "ab", "", "AB001", "", "POOL1_ADT_R1.fastq.gz"),
            ("BA_FLEX0002", "P_2", "10x Flex GEX", "GEX", "gex", "", "BC003", "", "POOL1_R1.fastq.gz"),
        )
        row = self.row(df, "BA_FLEX0001")
        self.assertEqual(row["probe_barcode_id"], "AB001;BC001;BC002")
        self.assertEqual(row["library_type"], "ADT;GEX")
        self.assertEqual(self.row(df, "BA_FLEX0002")["probe_barcode_id"], "BC003")

    def test_vdj_chains_merge(self):
        # Older manifests entered a V(D)J FASTQ once per chain (chain_type).
        df = self.prepare(
            ("BA_TCR00001", "P_1", "scTCR-Seq", "VDJ-T", "vdj", "TCRa", "", "", "W1_TCR_R1.fastq.gz"),
            ("BA_TCR00001", "P_1", "scTCR-Seq", "VDJ-T", "vdj", "TCRb", "", "", "W1_TCR_R1.fastq.gz"),
        )
        self.assertEqual(self.row(df, "BA_TCR00001")["chain_type"], "TCRa;TCRb")

    def sample_columns(self, *rows):
        header = HEADER + ("target_cell_number", "cell_entity")
        return script.prepare_manifest(manifest(tsv(header, *rows)))

    def test_blank_target_cell_number_and_cell_entity_take_the_bioassay_value(self):
        # Filled on the GEX row only; the ADT row leaves them blank.
        df = self.sample_columns(
            ("BA_CITE0001", "P_1", "CITE-Seq", "GEX", "gex", "", "", "", "W1_GEX_R1.fastq.gz", 10000, "Whole Cell"),
            ("BA_CITE0001", "P_1", "CITE-Seq", "ADT", "ab", "", "", "", "W1_ADT_R1.fastq.gz", "", ""),
        )
        row = self.row(df, "BA_CITE0001")
        self.assertEqual(str(row["target_cell_number"]), "10000")
        self.assertEqual(row["cell_entity"], "Whole Cell")

    def test_conflicting_target_cell_number_still_fails(self):
        with self.assertRaisesRegex(ValueError, "BA_CITE0001"):
            self.sample_columns(
                ("BA_CITE0001", "P_1", "CITE-Seq", "GEX", "gex", "", "", "", "W1_GEX_R1.fastq.gz", 10000, ""),
                ("BA_CITE0001", "P_1", "CITE-Seq", "ADT", "ab", "", "", "", "W1_ADT_R1.fastq.gz", 5000, ""),
            )
        self.assertTrue(Path("Bioassay_ID_multiple_rows.tsv").exists())

    def test_blank_sample_columns_are_not_filled_across_bioassays(self):
        df = self.sample_columns(
            ("BA_GEX00001", "P_1", "scRNA-Seq", "GEX", "gex", "", "", "", "A_R1.fastq.gz", 10000, ""),
            ("BA_GEX00002", "P_2", "scRNA-Seq", "GEX", "gex", "", "", "", "B_R1.fastq.gz", "", ""),
        )
        self.assertEqual(str(self.row(df, "BA_GEX00002")["target_cell_number"]), "")

    def test_na_from_data_modeling_counts_as_blank(self):
        # data-modeling writes missing values as NA (readr::write_tsv).
        df = self.sample_columns(
            ("BA_CITE0001", "P_1", "CITE-Seq", "GEX", "gex", "", "", "", "W1_GEX_R1.fastq.gz", 10000, "Whole Cell"),
            ("BA_CITE0001", "P_1", "CITE-Seq", "ADT", "ab", "NA", "NA", "NA", "W1_ADT_R1.fastq.gz", "NA", "NA"),
        )
        row = self.row(df, "BA_CITE0001")
        self.assertEqual(str(row["target_cell_number"]), "10000")
        self.assertEqual(row["cell_entity"], "Whole Cell")
        self.assertEqual(row["library_type"], "ADT;GEX")

    def test_na_merged_columns_drop_na(self):
        header = HEADER + ("sequencing_batch",)
        df = script.prepare_manifest(manifest(tsv(
            header,
            ("BA_CITE0001", "P_1", "CITE-Seq", "GEX", "gex", "NA", "NA", "NA", "W1_GEX_R1.fastq.gz", "B1"),
            ("BA_CITE0001", "P_1", "CITE-Seq", "ADT", "ab", "NA", "NA", "NA", "W1_ADT_R1.fastq.gz", "NA"),
        )))
        row = self.row(df, "BA_CITE0001")
        self.assertEqual(row["sequencing_batch"], "B1")
        self.assertEqual(row["chain_type"], "NA")

    def test_top_up_from_another_sequencing_run_merges(self):
        # A GEX top-up and an ADT library sequenced in other batches and delivered
        # to other folders are still one Bioassay.
        header = HEADER + ("sequencing_batch", "instrument_model", "aws_s3_path")
        df = script.prepare_manifest(manifest(tsv(
            header,
            ("BA_CITE0001", "P_1", "CITE-Seq", "GEX", "gex", "", "", "", "W1_GEX_R1.fastq.gz", "B1", "NovaSeq 6000", "s3://b/b1/"),
            ("BA_CITE0001", "P_1", "CITE-Seq", "GEX", "gex", "", "", "", "W1_GEX_TOPUP_R1.fastq.gz", "B2", "NovaSeq X", "s3://b/b2/"),
            ("BA_CITE0001", "P_1", "CITE-Seq", "ADT", "ab", "", "", "", "W1_ADT_R1.fastq.gz", "B2", "NovaSeq X", "s3://b/b2_adt/"),
        )))
        row = self.row(df, "BA_CITE0001")
        self.assertEqual(row["sequencing_batch"], "B1;B2")
        self.assertEqual(row["instrument_model"], "NovaSeq 6000;NovaSeq X")
        self.assertEqual(row["aws_s3_path"], "s3://b/b1/;s3://b/b2/;s3://b/b2_adt/")

    def test_single_cell_conflict_outside_library_columns_still_fails(self):
        with self.assertRaisesRegex(ValueError, "BA_CITE0001"):
            self.prepare(
                ("BA_CITE0001", "P_1", "CITE-Seq", "GEX", "gex", "", "", "", "W1_GEX_R1.fastq.gz"),
                ("BA_CITE0001", "P_2", "CITE-Seq", "ADT", "ab", "", "", "", "W1_ADT_R1.fastq.gz"),
            )
        self.assertTrue(Path("Bioassay_ID_multiple_rows.tsv").exists())

    def test_other_strategies_still_fail_on_differing_library_columns(self):
        with self.assertRaisesRegex(ValueError, "BA_RNA00001"):
            self.prepare(
                ("BA_RNA00001", "P_1", "RNA-Seq", "", "", "", "", 1000, "a_R1.fastq.gz"),
                ("BA_RNA00001", "P_1", "RNA-Seq", "", "", "", "", 2000, "b_R1.fastq.gz"),
            )

    def test_mixed_manifest_merges_only_single_cell_rows(self):
        df = self.prepare(
            ("BA_RNA00001", "P_1", "RNA-Seq", "", "", "", "", 1000, "a_R1.fastq.gz"),
            ("BA_CITE0001", "P_1", "CITE-Seq", "GEX", "gex", "", "", "", "W1_GEX_R1.fastq.gz"),
            ("BA_CITE0001", "P_1", "CITE-Seq", "ADT", "ab", "", "", "", "W1_ADT_R1.fastq.gz"),
        )
        self.assertEqual(len(df), 2)
        # total_reads is read as text here (the CITE rows leave it blank), as before this change
        self.assertEqual(str(self.row(df, "BA_RNA00001")["total_reads"]), "1000")
        self.assertEqual(self.row(df, "BA_CITE0001")["library_type"], "ADT;GEX")

    def test_manifest_without_experimental_strategy_keeps_old_behaviour(self):
        df = script.prepare_manifest(manifest(tsv(
            ("Bioassay_ID", "library_type", "file_name"),
            ("BA_X0000001", "GEX", "a_R1.fastq.gz"),
            ("BA_X0000001", "GEX", "a_R2.fastq.gz"),
        )))
        self.assertEqual(len(df), 1)
        with self.assertRaises(ValueError):
            script.prepare_manifest(manifest(tsv(
                ("Bioassay_ID", "library_type", "file_name"),
                ("BA_X0000001", "GEX", "a_R1.fastq.gz"),
                ("BA_X0000001", "ADT", "b_R1.fastq.gz"),
            )))


class TestBaidFromFileName(unittest.TestCase):
    def test_long_read_style_names(self):
        task = "0123abcd-4567-89ab-cdef-0123456789ab"
        cases = {
            f"itt-1001_{task}.BA_ABCDEFGH.web_summary.html": "BA_ABCDEFGH",
            f"itt-1001_{task}.BA_ABCDEFGH.vdj_t_clonotypes.csv": "BA_ABCDEFGH",
            f"SR009023_{task}.BA_04XR33G7.flnc.IsoSeqX_bc02_5p--IsoSeqX_3p.merged.bam": "BA_04XR33G7",
            f"BA_12345678_{task}_web_summary.html": "BA_12345678",
            f"itt-1001_{task}.config.csv": None,
        }
        for name, baid in cases.items():
            with self.subTest(name=name):
                match = script.BAID_RE.search(name)
                self.assertEqual(match.group(1) if match else None, baid)


if __name__ == "__main__":
    unittest.main()
