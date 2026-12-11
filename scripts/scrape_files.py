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
    "--folder",
    default=None,
    help="SevenBridges folder id. Lists all content in this folder, including subfolders.",
)
source.add_argument(
    "--file",
    default=None,
    help="SevenBridges file id. Lists all content in the file's parent folder, including subfolders.",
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

# Default folder IDs
PBTA_CBTN = api.files.get("5cddba54e4b07ea2551f80b3")
PBTA_PNOC = api.files.get("5d372cb5e4b07ea2a76aee63")
Chordoma = api.files.get("57ffeecce4b0144f66f0b21c")
# root folders of sicklera/pbta-and-normal-crams and childrens-bti/bti-idat-universe
PBTA_CRAMS = api.files.get("68cc43ab4d6ce41a79c14336")
IDAT_UNIVERSE = api.files.get("6a50f75008505474f8533832")

project = None
folders_to_process = None

if args.project:
    project = hf.parse_project(args.project)
    # a project's root folder lists the same content as the project itself
    folders_to_process = [api.files.get(api.projects.get(id=project).root_folder)]
elif args.file:
    file_obj = api.files.get(args.file)
    if not file_obj.parent:
        raise ValueError(f"File '{args.file}' has no parent folder to scrape")
    folders_to_process = [api.files.get(file_obj.parent)]
elif args.folder:
    folders_to_process = [api.files.get(args.folder)]
else:
    folders_to_process = [PBTA_CBTN, PBTA_PNOC, Chordoma, PBTA_CRAMS, IDAT_UNIVERSE]

# name the output after whatever was scraped
if project:
    output_name = project.split("/")[-1]
elif args.file or args.folder:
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


rows = []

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

        rows.append(row)

# Collect all columns
all_columns = set()
for row in rows:
    all_columns.update(row.keys())

columns = [
    "file_id",
    "file_name",
    "file_path",
] + sorted(
    c for c in all_columns
    if c not in {"file_id", "file_name", "file_path"}
)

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
