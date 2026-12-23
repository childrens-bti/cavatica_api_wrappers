"""Write a cellranger-cwl options TSV from a data-modeling manifest.

One task per Cell Ranger run: a manifest's 10x single-cell rows are grouped by
library_pool_id (a GEM well or a Flex pool), and each group becomes one row of
the options TSV for create_task_from_wf_cwl.py, with the cellranger_count app's
libraries, samples and fastqs inputs filled in from the manifest:

  - libraries: one <type>:<FASTQ prefix>[=<Bioassay_ID>] per FASTQ prefix, with the
    type from experimental_strategy and library_type (gex, ab, vdj_t, vdj_b)
  - samples (Flex): one <Bioassay_ID>=<probe barcode>[|...] per Cell Ranger sample,
    as BC001+AB001 pairs when every sample has one GEX and one antibody barcode
  - fastqs: the pool's FASTQ file names
  - probe_set (Flex): the probe set CSV the pool's rows name in probe_set
  - task_label: the library_pool_id, which create_task_from_wf_cwl.py appends to
    the task name so a batch's tasks can be told apart (it is not an app input)

It stops on anything the app would refuse, so tasks are not created that fail on
CAVATICA. Rows that are not FASTQs (file_format) are left out.
"""

from collections import defaultdict
import csv
import re
import sys

import click
from helper_functions.manifest_io import load_input, read_manifest

CONTEXT_SETTINGS = dict(help_option_names=["-h", "--help"])
FLEX = "10x Flex GEX"
SINGLE_CELL_STRATEGIES = (
    "scRNA-Seq", "snRNA-Seq", "CITE-Seq", "scTCR-Seq", "scBCR-Seq", FLEX,
)
# Library types in the order cellranger-cwl writes them to the Cell Ranger config.
LIBRARY_TYPES = ("gex", "ab", "vdj_t", "vdj_b")
FASTQ_RE = re.compile(r"^(.+)_S[0-9]+(_L[0-9]{3})?_[RI][0-9]_001\.fastq(\.gz)?$")
REQUIRED_COLUMNS = ("Bioassay_ID", "experimental_strategy", "library_pool_id", "file_name")
COLUMNS = (
    "app", "output_basename", "task_label", "libraries", "samples", "fastqs", "transcriptome",
    "probe_set", "feature_reference", "vdj_reference",
)


def library_type(row):
    """The cellranger-cwl library type of a manifest row."""
    strategy = row["experimental_strategy"]
    if strategy == "scTCR-Seq":
        return "vdj_t"
    if strategy == "scBCR-Seq":
        return "vdj_b"
    modality = row.get("library_type", "").strip().upper()
    if strategy in ("CITE-Seq", FLEX) and modality == "ADT":
        return "ab"
    if modality == "GEX" or (modality == "" and strategy in ("scRNA-Seq", "snRNA-Seq")):
        return "gex"
    raise click.ClickException(
        f"{row['file_name']}: library_type {row.get('library_type')!r} is not valid for {strategy}"
    )


def fastq_prefix(file_name):
    """Sample prefix of a 10x/bcl2fastq FASTQ name, as Cell Ranger reads it."""
    match = FASTQ_RE.match(file_name)
    if not match:
        raise click.ClickException(
            "FASTQ name does not follow the 10x/bcl2fastq pattern "
            f"<prefix>_S<n>_L<nnn>_R1_001.fastq.gz: {file_name}"
        )
    return match.group(1)


def flex_samples(pool, rows, has_ab):
    """The samples input of a Flex pool: probe barcodes per Bioassay ID."""
    barcodes = defaultdict(lambda: {"gex": [], "ab": []})
    for row in rows:
        barcode = row.get("probe_barcode_id", "").upper()
        if not barcode:
            raise click.ClickException(f"Flex pool {pool}: {row['file_name']} has no probe_barcode_id")
        found = barcodes[row["Bioassay_ID"]][library_type(row)]
        if barcode not in found:
            found.append(barcode)
    for baid, found in barcodes.items():
        if not found["gex"]:
            raise click.ClickException(f"Flex pool {pool}: {baid} has no GEX probe barcode")
    # Pair each sample's GEX and antibody barcode only when that is unambiguous;
    # otherwise list the GEX barcodes and let Cell Ranger pair them.
    paired = has_ab and all(len(f["gex"]) == 1 and len(f["ab"]) == 1 for f in barcodes.values())
    if has_ab and not paired:
        click.echo(f"Flex pool {pool}: not every sample has one GEX and one antibody probe barcode, "
                   "so the antibody barcodes are left out and Cell Ranger pairs them", err=True)
    samples = []
    for baid in sorted(barcodes):
        found = barcodes[baid]
        if paired:
            samples.append(f"{baid}={found['gex'][0]}+{found['ab'][0]}")
        else:
            samples.append(f"{baid}={'|'.join(sorted(found['gex']))}")
    return samples


def probe_set_file(pool, rows):
    """The probe set CSV of a Flex pool: its probe_set value, as a CAVATICA file name."""
    names = {row.get("probe_set", "").strip() for row in rows}
    if "" in names:
        raise click.ClickException(f"Flex pool {pool}: every row needs a probe_set")
    if len(names) > 1:
        raise click.ClickException(
            f"Flex pool {pool} names several probe sets ({', '.join(sorted(names))}); "
            "one Cell Ranger run takes one"
        )
    name = names.pop()
    return name if name.endswith((".csv", ".csv.gz", ".csv.zst")) else f"{name}.csv"


def check_bioassays(pool, prefixes):
    """The app's rules for Bioassay IDs across a GEM well's libraries."""
    baids = {}
    for lib_type, baid in prefixes.values():
        baids.setdefault(lib_type, set()).add(baid)
    # A library topped up under another prefix is one Bioassay.
    for lib_type, found in baids.items():
        if len(found) > 1:
            raise click.ClickException(
                f"library_pool_id {pool}: the {lib_type} libraries have several Bioassay_IDs "
                f"({', '.join(sorted(found))}); one GEM well has one {lib_type} library"
            )
    ba = {lib_type: found.pop() for lib_type, found in baids.items()}
    if "ab" in ba and ba["ab"] != ba.get("gex"):
        raise click.ClickException(
            f"library_pool_id {pool}: the GEX ({ba.get('gex')}) and antibody ({ba['ab']}) libraries "
            "need one Bioassay_ID; give both experimental_strategy CITE-Seq"
        )
    for lib_type in ("vdj_t", "vdj_b"):
        if lib_type in ba and ba[lib_type] == ba.get("gex"):
            raise click.ClickException(
                f"library_pool_id {pool}: the {lib_type} library has the GEX Bioassay_ID {ba[lib_type]}"
            )
    if "vdj_t" in ba and ba["vdj_t"] == ba.get("vdj_b"):
        raise click.ClickException(
            f"library_pool_id {pool}: the vdj_t and vdj_b libraries share the Bioassay_ID {ba['vdj_t']}"
        )


def check_flex_prefixes(pool, rows, prefixes):
    """A Flex top-up holds every sample of its library; two pools sharing a
    library_pool_id do not."""
    samples = defaultdict(set)
    for row in rows:
        samples[fastq_prefix(row["file_name"])].add(row["Bioassay_ID"])
    for lib_type in LIBRARY_TYPES:
        sets = {frozenset(samples[p]) for p, (t, _) in prefixes.items() if t == lib_type}
        if len(sets) > 1:
            names = ", ".join(sorted(p for p, (t, _) in prefixes.items() if t == lib_type))
            raise click.ClickException(
                f"Flex pool {pool}: the {lib_type} FASTQ prefixes {names} hold different samples, "
                "so they are not one library and its top-ups; is library_pool_id reused for two pools?"
            )


def pool_options(pool, rows, refs):
    """One options row (dict) for the rows of one library_pool_id."""
    flex = {row["experimental_strategy"] == FLEX for row in rows}
    if len(flex) > 1:
        raise click.ClickException(
            f"library_pool_id {pool} mixes {FLEX} rows with other strategies; "
            "a Flex pool and a GEM well are separate Cell Ranger runs"
        )
    flex = flex.pop()

    # FASTQ prefix -> (library type, Bioassay ID); a prefix is one library.
    prefixes = {}
    fastqs = set()
    for row in rows:
        prefix = fastq_prefix(row["file_name"])
        lib = (library_type(row), "" if flex else row["Bioassay_ID"])
        if prefixes.setdefault(prefix, lib) != lib:
            raise click.ClickException(
                f"library_pool_id {pool}: FASTQ prefix {prefix} is listed as both "
                f"{prefixes[prefix]} and {lib} (type, Bioassay_ID)"
            )
        fastqs.add(row["file_name"])
    types = {lib_type for lib_type, _ in prefixes.values()}
    if "ab" in types and "gex" not in types:
        raise click.ClickException(f"library_pool_id {pool} has an antibody library but no GEX library")
    if flex and types & {"vdj_t", "vdj_b"}:
        raise click.ClickException(f"Flex pool {pool} has VDJ libraries; Cell Ranger does not support that")
    if flex:
        check_flex_prefixes(pool, rows, prefixes)
    else:
        check_bioassays(pool, prefixes)

    libraries = [
        f"{lib_type}:{prefix}" + (f"={baid}" if baid else "")
        for lib_type in LIBRARY_TYPES
        for prefix, (t, baid) in sorted(prefixes.items())
        if t == lib_type
    ]
    options = {
        "libraries": ",".join(libraries),
        "samples": ",".join(flex_samples(pool, rows, "ab" in types)) if flex else "",
        "fastqs": ",".join(sorted(fastqs)),
    }
    options["probe_set"] = probe_set_file(pool, rows) if flex else ""
    needed = {
        "transcriptome": "gex" in types,
        "feature_reference": "ab" in types,
        "vdj_reference": bool(types & {"vdj_t", "vdj_b"}),
    }
    for ref, need in needed.items():
        if need and not refs[ref]:
            raise click.ClickException(f"library_pool_id {pool} needs --{ref.replace('_', '-')}")
        options[ref] = refs[ref] if need else ""
    return options


def make_options(manifest_rows, app, output_basename, refs, pools=()):
    """Options rows for every Cell Ranger run (library_pool_id) in a manifest."""
    rows = [
        row for row in manifest_rows
        if row.get("experimental_strategy") in SINGLE_CELL_STRATEGIES
        and row.get("file_format", "FASTQ").upper() in ("FASTQ", "")
    ]
    if not rows:
        raise click.ClickException("Manifest has no 10x single-cell rows")
    missing = [column for column in REQUIRED_COLUMNS if column not in rows[0]]
    if missing:
        raise click.ClickException(f"Manifest is missing column(s): {', '.join(missing)}")
    by_pool = defaultdict(list)
    for row in rows:
        for column in REQUIRED_COLUMNS:
            if not row[column]:
                raise click.ClickException(f"{row['file_name'] or 'a row'} has no {column}")
        by_pool[row["library_pool_id"]].append(row)
    for pool in by_pool:
        # The pool ID goes into the task name, where task_validator.py reads BAIDs.
        if re.search(r"BA_[A-Za-z0-9]{8}", pool):
            raise click.ClickException(f"library_pool_id must not contain a Bioassay ID: {pool}")
    unknown = sorted(set(pools) - set(by_pool))
    if unknown:
        raise click.ClickException(f"library_pool_id(s) not in the manifest: {', '.join(unknown)}")
    return [
        {"app": app, "output_basename": output_basename, "task_label": pool,
         **pool_options(pool, by_pool[pool], refs)}
        for pool in sorted(by_pool)
        if not pools or pool in pools
    ]


def write_options(options, out):
    """Write the options TSV, leaving out columns no task uses."""
    columns = [c for c in COLUMNS if any(row.get(c) for row in options)]
    writer = csv.DictWriter(out, fieldnames=columns, delimiter="\t", extrasaction="ignore",
                            lineterminator="\n")
    writer.writeheader()
    writer.writerows(options)


@click.command(context_settings=CONTEXT_SETTINGS, no_args_is_help=True)
@click.option("--manifest", required=True,
              help="data-modeling manifest (GitHub main-branch URL; local CSV/TSV files require --demo)")
@click.option("--app", required=True, help="cellranger_count app ID, e.g. division/project/cellranger-count/3")
@click.option("--output-basename", required=True,
              help="data-modeling project ID (e.g. itt-1001), never a Bioassay ID")
@click.option("--transcriptome", default="", help="Cell Ranger reference name in the project")
@click.option("--feature-reference", default="", help="Antibody feature reference CSV name in the project")
@click.option("--vdj-reference", default="", help="Cell Ranger VDJ reference name in the project")
@click.option("--pool", "pools", multiple=True, help="Only this library_pool_id (repeatable)")
@click.option("--out", type=click.File("w"), default="-", help="Options TSV to write (default: stdout)")
@click.option("--demo", is_flag=True, help="Allow a local manifest file")
def make_cellranger_options(manifest, app, output_basename, transcriptome,
                            feature_reference, vdj_reference, pools, out, demo):
    """Write a cellranger-cwl options TSV, one row per library_pool_id, from a manifest."""
    if re.search(r"BA_[A-Za-z0-9]{8}", output_basename):
        raise click.ClickException("--output-basename must not contain a Bioassay ID")
    refs = {"transcriptome": transcriptome, "feature_reference": feature_reference,
            "vdj_reference": vdj_reference}
    rows = read_manifest(load_input(manifest, demo=demo), manifest)
    options = make_options(rows, app, output_basename, refs, pools)
    write_options(options, out)
    print(f"Wrote {len(options)} task row(s)", file=sys.stderr)


if __name__ == "__main__":
    make_cellranger_options()
