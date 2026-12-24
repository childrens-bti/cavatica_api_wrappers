"""Add metadata to files in a project"""

import click
import re
import pandas as pd
from sevenbridges import Api
from sevenbridges.errors import SbgError
from helper_functions import helper_functions as hf

CONTEXT_SETTINGS = dict(help_option_names=["-h", "--help"])

# regex for extracting baid from file name:
BAID_RE = re.compile(r"(?<![A-Za-z0-9])(B[AS]_[A-Za-z0-9]{8})(?![A-Za-z0-9])")

# columns related to file name and read info, not bioassay metadata
UNNEEDED_COLS = [
    "file_name",
    "file_format",
    "file_hash_type",
    "file_size",
    "file_hash_value",
    "read_pair_number",
    "lane_number",
    "flow_cell_barcode",
    "reference_genome",
    "mean_coverage",
    "project",
    "adapter_sequencing",
]

# 10x single-cell strategies whose Bioassay can span several libraries or
# probe barcodes, each with its own manifest rows: CITE-seq GEX + ADT, a Flex
# sample with several probe barcodes or with GEX + ADT, a library and its
# top-ups (and, in older manifests, a V(D)J library entered once per chain).
# For these, library-level columns may differ within one Bioassay_ID and are
# merged instead of failing the duplicate check.
MULTI_LIBRARY_STRATEGIES = {
    "CITE-Seq",
    "10x Flex GEX",
    "scRNA-Seq",
    "snRNA-Seq",
    "scTCR-Seq",
    "scBCR-Seq",
}
LIBRARY_COLS = [
    "library_type",
    # feature_type and chain_type are no longer in the single-cell templates;
    # kept for older manifests that have them.
    "feature_type",
    "chain_type",
    "probe_barcode_id",
    "library_selection",
    "library_strand",
    "library_construction",
    "total_reads",
    "UMI_barcode_read",
    "UMI_barcode_offset",
    "UMI_barcode_size",
    "cell_barcode_read",
    "cell_barcode_offset",
    "cell_barcode_size",
    "cDNA_read",
    "cDNA_read_offset",
]
# Sequencing-run and delivery columns, which differ between a single-cell
# Bioassay's libraries when they were sequenced or delivered separately: a top-up
# from another run, or GEX, ADT and V(D)J libraries in their own folders. Merged
# like LIBRARY_COLS.
RUN_COLS = [
    "sequencing_batch",
    "sequencing_center",
    "instrument_model",
    "instrument_platform",
    "file_source_platform",
    "is_paired_end",
    "is_adapter_trimmed",
    "is_topoff",
    "local_dir_path",
    "aws_s3_path",
]
# Sample-level columns that should be the same on all of a single-cell
# Bioassay's rows, but are optional, so a submitter may fill them on only some
# (e.g. the GEX row, not the ADT or top-up rows). Blanks take the Bioassay's
# value; two different values are a data-entry conflict and still stop.
FILL_COLS = [
    "target_cell_number",
    "cell_entity",
]


def is_blank(value):
    """Empty, or data-modeling's NA (readr::write_tsv writes missing values as NA)."""
    return str(value).strip().upper() in ("", "NA")


def merge_values(values):
    """The one non-blank value if the rows agree, else the distinct non-blank values
    joined with ';' (sorted); the first value if all are blank."""
    filled = [v for v in values if not is_blank(v)]
    distinct = sorted({str(v) for v in filled})
    if not distinct:
        return values.iloc[0]
    return filled[0] if len(distinct) == 1 else ";".join(distinct)


def fill_blanks(values):
    """Blank values take the one non-blank value of the group; a conflict is left as is."""
    filled = {str(v) for v in values if not is_blank(v)}
    if len(filled) != 1:
        return values
    value = filled.pop()
    return values.map(lambda v: value if is_blank(v) else v)


def prepare_manifest(man_df):
    """
    One metadata row per Bioassay_ID.

    Drops file-level columns and duplicate rows. For single-cell strategies
    (MULTI_LIBRARY_STRATEGIES) the LIBRARY_COLS and RUN_COLS of a Bioassay's rows are merged
    (e.g. library_type "ADT;GEX"), and blank FILL_COLS take the Bioassay's value. Raises
    ValueError, writing the rows to Bioassay_ID_multiple_rows.tsv, if any Bioassay_ID still
    has several rows (e.g. two different target_cell_number values).
    """
    man_df = man_df.drop(UNNEEDED_COLS, errors="ignore", axis=1).drop_duplicates()

    if "experimental_strategy" in man_df.columns:
        multi = man_df["experimental_strategy"].isin(MULTI_LIBRARY_STRATEGIES)
        merge_cols = [c for c in LIBRARY_COLS + RUN_COLS if c in man_df.columns]
        fill_cols = [c for c in FILL_COLS if c in man_df.columns]
        if multi.any() and (merge_cols or fill_cols):
            sc = man_df[multi].copy()
            if merge_cols:
                merged = sc.groupby("Bioassay_ID", sort=False)[merge_cols].agg(merge_values)
                for col in merge_cols:
                    sc[col] = sc["Bioassay_ID"].map(merged[col])
            for col in fill_cols:
                sc[col] = sc.groupby("Bioassay_ID", sort=False)[col].transform(fill_blanks)
            man_df = pd.concat([man_df[~multi], sc]).drop_duplicates()

    # check manifest for Bioassay_IDs with multiple rows
    duplicate_bioassay_rows = man_df[
        man_df.duplicated(subset=["Bioassay_ID"], keep=False)
    ].sort_values("Bioassay_ID")
    if not duplicate_bioassay_rows.empty:
        duplicate_bioassay_rows.to_csv(
            "Bioassay_ID_multiple_rows.tsv", sep="\t", index=False
        )
        duplicate_ids = ", ".join(duplicate_bioassay_rows["Bioassay_ID"].unique())
        raise ValueError(
            "Manifest contains multiple metadata rows for Bioassay_ID(s): "
            f"{duplicate_ids}. See Bioassay_ID_multiple_rows.tsv"
        )
    return man_df


def get_task_files(task) -> list:
    """
    Get files from a task.

    Input:
    - task: SBG task object

    Returns:
    - list of file ids
    """

    files = []

    for out_key in task.outputs.keys():
        if type(task.outputs[out_key]) is list:
            for file in task.outputs[out_key]:
                if type(file) is list:
                    for f in file:
                        if f is not None:
                            files.append(f)
                else:
                    if file is not None:
                        files.append(file)
        else:
            if task.outputs[out_key] is not None:
                files.append(task.outputs[out_key])

    return files


@click.command(context_settings=CONTEXT_SETTINGS, no_args_is_help=True)
@click.option(
    "--profile",
    help="Profile to use from credentials file",
    default="cavatica",
    show_default=True,
)
@click.option("--project", help="Project ID")
@click.option("--task_file", help="File with task ids")
@click.option(
    "--manifest",
    "-m",
    help="Input Manifest file",
    required=True,
)
@click.option(
    "--output_file",
    "-o",
    help="Output filename",
    required=True,
)
@click.option("--debug", help="Print some debug messages", is_flag=True, default=False)
def add_metadata(profile, project, task_file, manifest, output_file, debug):
    """Add metadata to files on Cavatica"""

    project = hf.parse_project(project)

    # different "sample name" fields
    sample_fields = [
        "sample_name",
        "biospecimen_name",
        "tumor_name",
        "sample_id",
        "input_tumor_name",
    ]

    # read config file
    api = hf.parse_config(profile)

    # read manifest file
    man_df = pd.read_csv(manifest, sep="\t", keep_default_na=False)

    # one metadata row per Bioassay_ID (file columns dropped, library columns merged)
    man_df = prepare_manifest(man_df)

    if debug:
        print(man_df.columns)
        print(man_df.shape)

    # get all tasks or a list of tasks in a project
    tasks = []
    if project and task_file:
        raise ValueError("Either 'project' or 'task_file' must be set. Not Both.")
    elif project:
        tasks = hf.get_all_tasks(api, project)
    elif task_file:
        with open(task_file, "r") as f:
            for line in f:
                task_id = line.strip()
                task = api.tasks.get(id=task_id)
                tasks.append(task)
    else:
        raise ValueError("Either 'project' or 'task_file' must be set.")

    out_df = pd.DataFrame()

    file_rows = []
    for task in tasks:

        if debug:
            print(task.name)

        if task.status == "COMPLETED":
            # get the sample name from the task
            task_sample_name = None
            matches = [task.inputs[key] for key in sample_fields if key in task.inputs]
            if len(matches) > 1:
                print(matches)
                raise ValueError(f"Expected exactly one match, got {len(matches)}")
            elif len(matches) == 1:
                task_sample_name = matches[0]

            # get output files from task
            task_files = get_task_files(task)

            for file in task_files:

                # make sure file actually exists
                try:
                    file_obj = api.files.get(id=file)
                except Exception as e:
                    print(f"Problem retrieving {file.id},{file.name}: {e}")
                    continue

                sample_name = None
                if not task_sample_name:
                    # try to parse sample name from file name
                    match = BAID_RE.search(file.name)
                    sample_name = match.group(1) if match else None
                
                if not sample_name and not task_sample_name:
                    print(f"Could not determine sample_name for {file_obj.id}, {file_obj.name} skipping")
                    continue

                file_rows.append(
                    {
                        "id": file_obj.id,
                        "name": file_obj.name,
                        "project": task.project,
                        "Bioassay_ID": sample_name if sample_name else task_sample_name,
                    }
                )


    # make df out of file rows
    file_df = pd.DataFrame(file_rows)

    if debug:
        print(len(file_rows))
        print(file_df.columns)
        print(file_df.shape)

    # Merge metadata to create output manifest
    file_df = pd.merge(file_df, man_df, on="Bioassay_ID")

    if debug:
        print(file_df.columns)
        print(file_df.shape)
    file_df.to_csv(output_file, sep="\t", index=False)


if __name__ == "__main__":
    add_metadata()
