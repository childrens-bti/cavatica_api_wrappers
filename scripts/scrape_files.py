import argparse
import csv
import re
from datetime import date
from pathlib import Path

from helper_functions import helper_functions as hf

parser = argparse.ArgumentParser()
source = parser.add_mutually_exclusive_group()
source.add_argument(
    "--project",
    default=None,
    help="Project id (e.g. 'childrens-bti/rokita-itt-913') or project URL. "
    "Lists all files in the project, including subfolders.",
)
source.add_argument(
    "--folder-id",
    default=None,
    help="SevenBridges folder id. Lists all content in this folder, including subfolders.",
)
parser.add_argument(
    "--profile",
    default="cavatica",
    help="Profile to use from credentials file (default: cavatica)",
)
parser.add_argument(
    "--output-dir",
    default=".",
    help="Directory to write the TSV to; created if missing (default: current directory)",
)
args = parser.parse_args()

# Create API connection
api = hf.parse_config(args.profile)

# Default folder IDs, scraped when no source is given
DEFAULT_FOLDER_IDS = [
    "5cddba54e4b07ea2551f80b3",  # PBTA-CBTN
    "5d372cb5e4b07ea2a76aee63",  # PBTA-PNOC
    "57ffeecce4b0144f66f0b21c",  # Chordoma
    "68cc43ab4d6ce41a79c14336",  # sicklera/pbta-and-normal-crams (root folder)
    "6a50f75008505474f8533832",  # childrens-bti/bti-idat-universe (root folder)
]

project = None
folders_to_process = None

if args.project:
    project = hf.parse_project(args.project)
    # a project's root folder lists the same content as the project itself
    folders_to_process = [api.files.get(api.projects.get(id=project).root_folder)]
elif args.folder_id:
    folders_to_process = [api.files.get(args.folder_id)]
else:
    folders_to_process = [api.files.get(folder_id) for folder_id in DEFAULT_FOLDER_IDS]

# name the output after whatever was scraped
if project:
    output_name = project.split("/")[-1]
elif args.folder_id:
    output_name = folders_to_process[0].name
else:
    output_name = "cavatica"

output_name = re.sub(r"[^\w.-]+", "_", output_name)
scrape_date = date.today().strftime("%Y%m%d")
output_dir = Path(args.output_dir).expanduser()
output_dir.mkdir(parents=True, exist_ok=True)
output_file = output_dir / f"{output_name}_files_{scrape_date}.tsv"

def path_from_root(folder):
    """Full path of a folder, starting at its project's root folder."""
    parts = [folder.name]
    parent_id = folder.parent
    while parent_id:
        parent = api.files.get(parent_id)
        parts.append(parent.name)
        parent_id = parent.parent
    return "/".join(reversed(parts))


FIXED_COLUMNS = [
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
    start_path = path_from_root(target_folder)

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

columns = FIXED_COLUMNS + sorted(c for c in all_columns if c not in FIXED_COLUMNS)

with open(output_file, "w", newline="") as out:
    writer = csv.DictWriter(
        out,
        fieldnames=columns,
        delimiter="\t",
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)

print(f"Wrote {len(rows)} records to {output_file}")
