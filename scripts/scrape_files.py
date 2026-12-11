import csv
import re
from datetime import date
from pathlib import Path

import click

from helper_functions import helper_functions as hf

CONTEXT_SETTINGS = dict(help_option_names=["-h", "--help"])

# Default folder IDs, scraped when no source is given
DEFAULT_FOLDER_IDS = [
    "5cddba54e4b07ea2551f80b3",  # PBTA-CBTN
    "5d372cb5e4b07ea2a76aee63",  # PBTA-PNOC
    "57ffeecce4b0144f66f0b21c",  # Chordoma
    "68cc43ab4d6ce41a79c14336",  # sicklera/pbta-and-normal-crams (root folder)
    "6a50f75008505474f8533832",  # childrens-bti/bti-idat-universe (root folder)
]


def path_from_root(api, folder):
    """Full path of a folder, starting at its project's root folder."""
    parts = [folder.name]
    parent_id = folder.parent
    while parent_id:
        parent = api.files.get(parent_id)
        parts.append(parent.name)
        parent_id = parent.parent
    return "/".join(reversed(parts))


@click.command(context_settings=CONTEXT_SETTINGS)
@click.option(
    "--project",
    default=None,
    help="Project id (e.g. 'childrens-bti/rokita-itt-913') or project URL. "
    "Lists all files in the project, including subfolders.",
)
@click.option(
    "--folder-id",
    default=None,
    help="SevenBridges folder id. Lists all content in this folder, including subfolders.",
)
@click.option(
    "--profile",
    default="cavatica",
    show_default=True,
    help="Profile to use from credentials file",
)
@click.option(
    "--output-dir",
    default=".",
    show_default=True,
    help="Directory to write the TSV to; created if missing",
)
def scrape_files(project, folder_id, profile, output_dir):
    """
    List every file under a project or folder, including all subfolders, with its
    metadata and storage location, and write one row per file to a TSV.
    With no --project or --folder-id, scrapes the default folders.
    """
    if project and folder_id:
        raise click.UsageError("Give either --project or --folder-id, not both.")

    # Create API connection
    api = hf.parse_config(profile)

    if project:
        project = hf.parse_project(project)
        # a project's root folder lists the same content as the project itself
        folders_to_process = [api.files.get(api.projects.get(id=project).root_folder)]
    elif folder_id:
        folders_to_process = [api.files.get(folder_id)]
    else:
        folders_to_process = [api.files.get(f_id) for f_id in DEFAULT_FOLDER_IDS]

    # name the output after whatever was scraped
    if project:
        output_name = project.split("/")[-1]
    elif folder_id:
        output_name = folders_to_process[0].name
    else:
        output_name = "cavatica"

    output_name = re.sub(r"[^\w.-]+", "_", output_name)
    scrape_date = date.today().strftime("%Y%m%d")
    output_dir = Path(output_dir).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"{output_name}_files_{scrape_date}.tsv"

    fixed_columns = [
        "file_id",
        "file_name",
        "file_path",
        "project",
        "storage_type",
        "volume",
        "volume_location",
        "s3_uri",
    ]

    rows = []
    volume_roots = {}  # volume -> (bucket, prefix), resolved once per volume

    for target_folder in folders_to_process:
        start_path = path_from_root(api, target_folder)

        for f, file_path in hf.iter_folder_files(target_folder, start_path):
            row = {
                "file_id": f.id,
                "file_name": f.name,
                "file_path": file_path,
            }

            if getattr(f, "metadata", None):
                row.update(f.metadata)

            # set after metadata so these always hold Cavatica's values
            storage = getattr(f, "storage", None)
            row["project"] = f.project
            row["storage_type"] = getattr(storage, "type", None) or ""
            row["volume"] = getattr(storage, "volume", None) or ""
            row["volume_location"] = getattr(storage, "location", None) or ""
            row["s3_uri"] = hf.file_s3_uri(f, volume_roots)

            rows.append(row)

    # Collect all columns
    all_columns = set()
    for row in rows:
        all_columns.update(row.keys())

    columns = fixed_columns + sorted(c for c in all_columns if c not in fixed_columns)

    with open(output_file, "w", newline="") as out:
        writer = csv.DictWriter(
            out,
            fieldnames=columns,
            delimiter="\t",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)

    click.echo(f"Wrote {len(rows)} records to {output_file}")


if __name__ == "__main__":
    scrape_files()
