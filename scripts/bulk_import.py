import time

import click
from sevenbridges.errors import SbgError
from helper_functions import helper_functions as hf
from tqdm import tqdm
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

CONTEXT_SETTINGS = dict(help_option_names=["-h", "--help"])
CHUNK_SIZE = 100  # API allows up to 100 import items per call


def parse_s3_uri(uri):
    """Return the bucket and object key from an S3 URI."""
    parsed = urlparse(str(uri))
    key = parsed.path.lstrip("/")
    if parsed.scheme != "s3" or not parsed.netloc or not key:
        raise click.BadParameter(f"Invalid S3 URI: {uri}")
    return parsed.netloc, key


def parse_manifest(manifest_path):
    """
    Parse manifest file combining s3 path and file name columns.

    Inputs:
        manifest_path: str, path to the manifest file (CSV or TSV)
    Returns:
        List of S3 key paths/objects
    """
    import boto3
    import pandas as pd

    # Determine the file type based on the extension
    if manifest_path.endswith(".csv"):
        df = pd.read_csv(manifest_path)
    elif manifest_path.endswith(".tsv"):
        df = pd.read_csv(manifest_path, sep="\t")
    else:
        raise ValueError("Manifest file must be either CSV or TSV format.")

    # Check for required columns
    required_columns = ["file_name", "aws_s3_path"]
    for col in required_columns:
        if col not in df.columns:
            raise ValueError(f"Manifest file is missing required column: {col}")

    # Combine s3_path and file_name to create full S3 key paths
    s3_keys = df.apply(
        lambda row: f"{row['aws_s3_path'].rstrip('/')}/{row['file_name']}", axis=1
    ).tolist()

    parsed_s3_keys = [
        (s3_uri, *parse_s3_uri(s3_uri)) for s3_uri in s3_keys
    ]

    # Verify objects concurrently since each existence check is a network call.
    s3 = boto3.client("s3")

    def object_exists(parsed_s3_key):
        s3_uri, bucket, key = parsed_s3_key
        try:
            s3.head_object(Bucket=bucket, Key=key)
            return None
        except Exception as error:
            return s3_uri, error

    worker_count = min(32, len(s3_keys)) or 1
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        missing = [
            result for result in executor.map(object_exists, parsed_s3_keys) if result
        ]

    if missing:
        details = ", ".join(uri for uri, _ in missing[:10])
        if len(missing) > 10:
            details += f", ... ({len(missing)} total)"
        raise ValueError(
            f"S3 object(s) not found or inaccessible: {details} \n first check that you are logged in to AWS"
        )

    # Return the validated object keys without the bucket or s3:// prefix.
    s3_keys = [key for _, _, key in parsed_s3_keys]

    return s3_keys


# Manifest column -> Cavatica metadata key, set on files imported with --manifest.
# The Kids First keys hold the external IDs; Bioassay_ID keeps its own key.
MANIFEST_METADATA_FIELDS = {
    "Bioassay_ID": "Bioassay_ID",
    "external_participant_id": "Kids First Participant ID",
    "external_event_id": "sample_id",
    "external_aliquot_id": "aliquot_id",
    "cohort_participant_id": "case_id",
    "sample_type": "sample_type",
    "experimental_strategy": "experimental_strategy",
    "instrument_platform": "platform",
    "reported_gender": "gender",
}
MISSING_VALUES = {"", "NA"}


def manifest_metadata(manifest_path):
    """
    Build Cavatica metadata for each file in a manifest.

    Inputs:
        manifest_path: str, path to the manifest file (CSV or TSV)
    Returns:
        Dict of S3 object key (without bucket) -> metadata dict. Only columns in
        MANIFEST_METADATA_FIELDS are used; empty and NA values are skipped.
    """
    import pandas as pd

    sep = "\t" if manifest_path.endswith(".tsv") else ","
    df = pd.read_csv(manifest_path, sep=sep, dtype=str, keep_default_na=False)

    metadata = {}
    for row in df.to_dict("records"):
        _, key = parse_s3_uri(f"{row['aws_s3_path'].rstrip('/')}/{row['file_name']}")
        metadata[key] = {
            meta_key: row[column].strip()
            for column, meta_key in MANIFEST_METADATA_FIELDS.items()
            if column in row and row[column].strip() not in MISSING_VALUES
        }

    return metadata


def load_s3_keys(file_path):
    """Read S3 key paths/objects from a text file, one per line."""
    with open(file_path) as f:
        return [line.strip() for line in f if line.strip()]


def chunk_list(items, size):
    """Split a list into chunks of up to 100 items."""
    for i in range(0, len(items), size):
        yield items[i : i + size]


def build_import_item(volume, s3_key_object, project, parent=None):
    """Import item for bulk_submit; imports into the parent folder if given,
    otherwise into the project root (the API accepts only one of the two)."""
    item = {
        "volume": volume,
        "location": s3_key_object,
    }
    if parent:
        item["parent"] = parent
    else:
        item["project"] = project
    return item


def resolve_folder_path(api, project, path):
    """
    Find a folder by its path under a project's root, e.g. "source-data/CBTN-Methylation".

    Returns:
        The folder object. Raises click.ClickException if any part of the path
        is not an existing folder (folders are not created).
    """
    folder = api.files.get(id=api.projects.get(id=project).root_folder)
    walked = []

    for part in [p for p in path.strip("/").split("/") if p]:
        match = None
        offset = 0
        while match is None:
            page = folder.list_files(limit=CHUNK_SIZE, offset=offset)
            if len(page) == 0:
                break
            match = next((f for f in page if f.is_folder() and f.name == part), None)
            offset += len(page)
            if offset >= page.total:
                break

        walked.append(part)
        if match is None:
            raise click.ClickException(
                f"Folder {'/'.join(walked)!r} not found in project {project!r}"
            )
        folder = match

    return folder


def wait_for_imports(api, import_ids, poll_seconds=10, timeout_seconds=3600):
    """
    Poll import jobs until each is COMPLETED or FAILED, or the timeout passes.

    Returns:
        Dict of import id -> import job, as last seen.
    """
    jobs = {}
    deadline = time.monotonic() + timeout_seconds
    pending = list(import_ids)

    while pending:
        for chunk in chunk_list(pending, CHUNK_SIZE):
            for record in api.imports.bulk_get(imports=chunk):
                if record.valid:
                    jobs[record.resource.id] = record.resource

        pending = [
            import_id
            for import_id in import_ids
            if import_id not in jobs or jobs[import_id].state not in ("COMPLETED", "FAILED")
        ]
        click.echo(
            f"Imports finished: {len(import_ids) - len(pending)}/{len(import_ids)}"
        )
        if not pending:
            break
        if time.monotonic() > deadline:
            click.echo(
                f"[warning] {len(pending)} import(s) still not finished after {timeout_seconds}s"
            )
            break
        time.sleep(poll_seconds)

    return jobs


def update_imported_files(api, import_ids, metadata_by_key, tags=(), **wait_kwargs):
    """
    Wait for imports to finish, then add manifest metadata and tags to the imported files.

    Inputs:
        import_ids: list of submitted import job ids
        metadata_by_key: dict of S3 object key -> metadata, from manifest_metadata()
        tags: tags to add to every imported file; existing tags are kept
    Returns:
        (number of files updated, list of import ids that did not complete)
    """
    jobs = wait_for_imports(api, import_ids, **wait_kwargs)

    not_completed = []
    metadata_by_file_id = {}
    for import_id in import_ids:
        job = jobs.get(import_id)
        if job is None or job.state != "COMPLETED":
            not_completed.append(import_id)
            continue

        metadata = metadata_by_key.get(job.source.location, {})
        if metadata or tags:
            metadata_by_file_id[job.result.id] = metadata

    # fetch and edit files 100 at a time; bulk_edit keeps fields that aren't sent
    updated = 0
    for chunk in chunk_list(list(metadata_by_file_id), CHUNK_SIZE):
        files = []
        for record in api.files.bulk_get(files=chunk):
            if not record.valid:
                click.echo(f"[error] Could not fetch imported file: {record.error}")
                continue
            file_obj = record.resource
            file_obj.metadata = {
                **(file_obj.metadata or {}),
                **metadata_by_file_id[file_obj.id],
            }
            existing_tags = list(file_obj.tags or [])
            file_obj.tags = existing_tags + [t for t in tags if t not in existing_tags]
            files.append(file_obj)

        if not files:
            continue
        for record in api.files.bulk_edit(files=files):
            if record.valid:
                updated += 1
            else:
                click.echo(f"[error] Could not update file: {record.error}")

    return updated, not_completed


@click.command(context_settings=CONTEXT_SETTINGS, no_args_is_help=True)
@click.option(
    "--project",
    required=True,
    help="Destination Cavatica project, for example: childrens-bti/cavatica-bulk-import-dev",
)
@click.option(
    "--volume",
    required=True,
    help="Cavatica volume name associated with your S3 bucket",
)
@click.option(
    "--s3-keys-file",
    "s3_keys_file",
    help=(
        "Text file containing S3 object keys (file paths), one per line. This is NOT an AWS authentication/access key , use S3 object paths (e.g. path/within/volume/file.raw)."
    ),
)
@click.option(
    "--profile",
    default="cavatica",
    show_default=True,
    help="Credentials profile to use e.g. cavatica or turbo",
)
@click.option(
    "--manifest",
    help="Path to a manifest file (CSV or TSV) containing S3 keys and metadata. If provided, the script will read S3 keys from the manifest instead of a separate text file.",
)
@click.option(
    "--folder",
    "folder_path",
    default=None,
    help="Existing folder to import into, as a path under the project root (e.g. source-data/CBTN-Methylation). Without it, files are imported into the project root.",
)
@click.option(
    "--tag",
    "tags",
    multiple=True,
    help="Tag to add to every imported file; repeat for several (e.g. --tag pbta --tag cbtn). Existing tags are kept.",
)
@click.option(
    "--run",
    is_flag=True,
    default=False,
    help="Actually submit the imports. Without this flag, the script only does a dry run.",
)
def bulk_import(project, volume, s3_keys_file, profile, manifest, folder_path, tags, run):
    """
    Bulk import files from an S3-backed volume into a Cavatica project.
    The script reads S3 keys from a text file, groups them into batches of 100,
    and submits each batch with api.imports.bulk_submit().
    """
    api = hf.parse_config(profile)
    project = hf.parse_project(project)
    try:
        api.projects.get(id=project)
    except SbgError as exc:
        raise click.ClickException(
            f"Unable to find or access project {project!r}: {exc}"
        ) from exc

    parent_folder = resolve_folder_path(api, project, folder_path).id if folder_path else None

    volume_parts = volume.split("/")
    if len(volume_parts) != 2 or not all(volume_parts):
        raise ValueError(
            f"ERROR: Volume {volume} is not in the correct format, please provide a volume ID in the format 'owner/volume-name'"
        )

    if manifest and s3_keys_file:
        raise ValueError(
            "Please provide either a manifest file or an S3 keys file, not both."
        )
    elif s3_keys_file:
        s3_keys = load_s3_keys(s3_keys_file)
    elif manifest:
        s3_keys = parse_manifest(manifest)
    else:
        raise ValueError("Please provide either a manifest file or an S3 keys file.")

    metadata_by_key = manifest_metadata(manifest) if manifest else {}
    tags = list(dict.fromkeys(tags))  # drop repeats, keep order

    all_items = [
        build_import_item(volume, key, project, parent_folder) for key in s3_keys
    ]
    chunks = list(chunk_list(all_items, CHUNK_SIZE))

    destination = f"{project}/{folder_path.strip('/')}" if folder_path else f"{project} (root)"
    click.echo(f"Importing into {destination}.")
    click.echo(f"Loading {len(s3_keys)} S3 key(s).")
    click.echo(f"Prepared {len(chunks)} chunk(s).")

    if not run:
        if metadata_by_key:
            example_key = next(iter(metadata_by_key))
            click.echo(
                f"[dry-run] Metadata to add, e.g. {example_key}: {metadata_by_key[example_key]}"
            )
        if tags:
            click.echo(f"[dry-run] Tags to add to every file: {tags}")
        click.echo("[dry-run] Nothing was submitted.")
        return

    import_ids = []
    for i, chunk in enumerate(
        tqdm(chunks, desc="Submitting chunks", unit="chunk"), start=1
    ):
        click.echo(f"Submitting chunk {i}/{len(chunks)} with {len(chunk)} item(s)...")
        try:
            records = api.imports.bulk_submit(imports=chunk)
        except SbgError as e:
            click.echo(f"[error] Chunk {i} failed: {e}")
            continue

        for record in records:
            if record.valid:
                import_ids.append(record.resource.id)
            else:
                click.echo(f"[error] Import not submitted: {record.error}")

    if (metadata_by_key or tags) and import_ids:
        click.echo("Waiting for imports to finish before adding metadata/tags...")
        updated, not_completed = update_imported_files(
            api, import_ids, metadata_by_key, tags
        )
        click.echo(f"Added metadata/tags to {updated} file(s).")
        if not_completed:
            click.echo(
                f"[error] {len(not_completed)} import(s) did not complete; no metadata/tags added: "
                + ", ".join(not_completed)
            )

    click.echo("Done.")


if __name__ == "__main__":
    bulk_import()
