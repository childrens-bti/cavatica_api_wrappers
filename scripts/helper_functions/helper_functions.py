"""Helper functions for sbg python api"""

import configparser
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse
from sevenbridges import Api
from sevenbridges.errors import SbgError
from sevenbridges.http.error_handlers import rate_limit_sleeper, maintenance_sleeper

# set api limit for pagination
LIMIT = 100


def get_all_files_folder(api, folder) -> list:
    """
    Get all files in a folder including in sub folders
    Inputs:
    - api: api obejct
    - folder: file object with is_folder() == True
    Returns:
    - list of file objects in the folder and subfolders
    """

    all_files = []

    if folder.is_folder() == False:
        raise ValueError(f"ERROR: File {folder.name} is not a folder")
    
    # get all of the files in a folder
    folder_files = folder.list_files(limit=LIMIT)
    all_files.extend(folder_files)
    received = LIMIT
    while received < folder_files.total:
        folder_files = folder.list_files(limit=LIMIT, offset=received)
        all_files.extend(folder_files)
        received += LIMIT

    # check if any of the files are a folder
    for file in all_files:
        if file.is_folder() == True:
            received = LIMIT
            folder_files = file.list_files(limit=LIMIT)
            all_files.extend(folder_files)
            while received < folder_files.total:
                folder_files = file.list_files(limit=LIMIT, offset=received)
                all_files.extend(folder_files)
                received += LIMIT

    return all_files


def iter_folder_files(folder, folder_path=None):
    """
    Yield every regular file under a folder, at any depth, with its path.
    Inputs:
    - folder: file object with is_folder() == True
    - folder_path: path to use for the folder itself (default: folder.name)
    Yields:
    - (file object, path) tuples, where path is "<folder_path>/.../<file name>".
      Folders themselves are not yielded, and file names are not modified.
    """
    if not folder.is_folder():
        raise ValueError(f"ERROR: File {folder.name} is not a folder")

    folders_to_visit = [(folder, folder_path or folder.name)]

    while folders_to_visit:
        current, current_path = folders_to_visit.pop()
        offset = 0

        while True:
            page = current.list_files(limit=LIMIT, offset=offset)
            received = len(page)
            if received == 0:
                break

            for child in page:
                child_path = f"{current_path}/{child.name}"
                if child.is_folder():
                    folders_to_visit.append((child, child_path))
                else:
                    yield child, child_path

            offset += received
            if offset >= page.total:
                break


def s3_root_from_download_url(url, location):
    """
    Work out a volume's S3 bucket and prefix from one of its files.
    The volume's own settings can't be read for volumes we don't own, but a
    file's presigned download URL holds the bucket and the object key, and the
    key is always [prefix/] + the file's storage location.
    Inputs:
    - url: the file's download_info().url
    - location: the file's storage.location
    Returns:
    - (bucket, prefix) tuple, prefix "" when the volume has none, or None if
      the URL is not an S3 URL or its key doesn't end with the location.
    """
    parsed = urlparse(url)
    host = parsed.netloc
    key = unquote(parsed.path.lstrip("/"))
    if not host.endswith(".amazonaws.com"):
        return None

    if host.startswith("s3.") or host.startswith("s3-"):
        # path style: s3.<region>.amazonaws.com/<bucket>/<key>
        if "/" not in key:
            return None
        bucket, key = key.split("/", 1)
    else:
        # virtual-host style: <bucket>.s3.<region>.amazonaws.com/<key>
        bucket = host.split(".s3", 1)[0]

    location = location.lstrip("/")
    if not location or not key.endswith(location):
        return None
    prefix = key[: -len(location)].rstrip("/")
    if prefix and not key.startswith(prefix + "/"):
        return None
    return bucket, prefix


def file_s3_uri(file, volume_roots):
    """
    S3 URI of a volume-stored file, e.g. s3://<bucket>/<prefix>/<location>.
    Inputs:
    - file: file object with a storage attribute
    - volume_roots: dict cache of volume -> (bucket, prefix) or None; each
      volume is resolved once, from the first of its files seen
    Returns:
    - the URI, or "" for files not on a volume and for volumes that could not
      be resolved. The presigned download URL is never returned or logged.
    """
    storage = getattr(file, "storage", None)
    volume = getattr(storage, "volume", None)
    location = getattr(storage, "location", None)
    if not volume or not location:
        return ""

    if volume not in volume_roots:
        try:
            volume_roots[volume] = s3_root_from_download_url(
                file.download_info().url, location
            )
        except SbgError as e:
            print(f"Could not resolve S3 bucket of volume {volume}: {e}", file=sys.stderr)
            volume_roots[volume] = None

    root = volume_roots[volume]
    if root is None:
        return ""
    bucket, prefix = root
    key = f"{prefix}/{location.lstrip('/')}" if prefix else location.lstrip("/")
    return f"s3://{bucket}/{key}"


def get_all_files(api, project) -> list:
    """
    Get all files in a project including in folders
    Inputs:
    - api: api obejct
    - project: project name
    Returns:
    - list of file objects in the project and subfolders
    """
    all_files = []

    # get all files in the project
    project_obj = api.projects.get(id=project)

    # query project for all files using pagination
    project_files = project_obj.get_files(limit=LIMIT)
    all_files.extend(project_files)
    received = LIMIT
    while received < project_files.total:
        project_files = project_obj.get_files(limit=LIMIT, offset=received)
        all_files.extend(project_files)
        received += LIMIT

    # check if any of the files are a folder
    for file in all_files:
        if file.is_folder() == True:
            received = LIMIT
            folder_files = file.list_files(limit=LIMIT)
            all_files.extend(folder_files)
            while received < folder_files.total:
                folder_files = file.list_files(limit=LIMIT, offset=received)
                all_files.extend(folder_files)
                received += LIMIT

    return all_files


def find_file_in_folder(folder, search_name, result_list=None):
    """
    Search for a file within a folder in a project.
    Inputs:
    - folder: folder object
    - search_name: file name to search for
    Returns:
    - result_list: list of all results from recursive query
    """

    if result_list is None:
        result_list = []

    for file in folder:
        if file.name == search_name:
            result_list.append(file)
        elif file.is_folder() == True:
            # get all files in the folder using pagination
            received = LIMIT
            new_folder = file.list_files(limit=LIMIT)
            find_file_in_folder(new_folder, search_name, result_list)
            while received < new_folder.total:
                find_file_in_folder(
                    file.list_files(limit=LIMIT, offset=received),
                    search_name,
                    result_list,
                )
                received += LIMIT

    return result_list


def get_file_obj(api, project, file_name) -> str:
    """
    Lookup the file id for a file in a project.
    Inputs:
    - api: api obejct
    - project: project name
    - file_name: file name to lookup
    Returns:
    - file_obj: api file object
    """
    file_obj = None

    # first search for the file directly
    files = api.files.query(project=project, names=[file_name])
    if len(files) == 0:
        found_files = []

        # search for the file in the project

        # get all files in the project
        project_obj = api.projects.get(id=project)

        # query project for all files using pagination
        received = LIMIT
        project_files = project_obj.get_files(limit=LIMIT)
        found_files = find_file_in_folder(project_files, file_name)
        while received < project_files.total:
            project_files = project_obj.get_files(limit=LIMIT, offset=received)
            found_files.extend(find_file_in_folder(project_files, file_name))
            received += LIMIT

        if len(found_files) == 0:
            raise FileNotFoundError(
                f"ERROR: File {file_name} not found in project {project}"
            )
        elif len(found_files) > 1:
            print(
                f"ERROR: Multiple files found with name {file_name} in project {project}"
            )
            exit(1)
        else:
            file_obj = found_files[0]

    elif len(files) > 1:
        print(f"ERROR: Multiple files found with name {file_name} in project {project}")
        exit(1)
    else:
        file_obj = files[0]

    return file_obj


def get_all_tasks(api, project):
    """
    Get all tasks in a project.
    """
    tasks = []
    received = LIMIT
    project_tasks = api.tasks.query(project=project, limit=LIMIT)
    tasks.extend(project_tasks)
    while received < project_tasks.total:
        project_tasks = api.tasks.query(project=project, limit=LIMIT, offset=received)
        tasks.extend(project_tasks)
        received += LIMIT

    return tasks


def query_tasks(api, **kwargs):
    """
    Query tasks available to user with kwargs as query parameters
    for example: project, status, created_from, etc.
    """
    tasks = []
    received = LIMIT
    project_tasks = api.tasks.query(limit=LIMIT, **kwargs)
    tasks.extend(project_tasks)
    while received < project_tasks.total:
        project_tasks = api.tasks.query(limit=LIMIT, offset=received, **kwargs)
        tasks.extend(project_tasks)
        received += LIMIT

    return tasks


def _query_projects_resilient(api, offset, limit, owner=None):
    """
    Fetch one page of api.projects.query(), skipping any individual project
    the platform can't serialize instead of failing the whole page. Some
    projects 500 on the full-field expansion the SDK always requests (seen
    with cavatica/pnoc-dipg-pa-02) - bisect a failing page down to isolate
    and skip just the broken record(s).
    """
    try:
        query = {} if owner is None else {"owner": owner}
        return list(api.projects.query(limit=limit, offset=offset, **query))
    except SbgError as e:
        if limit == 1:
            print(
                f"WARNING: skipping project at offset {offset} "
                f"(server error: {e.message})",
                file=sys.stderr,
            )
            return []
        mid = limit // 2
        return _query_projects_resilient(api, offset, mid, owner) + _query_projects_resilient(
            api, offset + mid, limit - mid, owner
        )


def get_all_projects(api, strict=False, owner=None):
    """
    Get all projects the user has access to. Projects the platform can't
    serialize are skipped with a warning (see _query_projects_resilient)
    rather than aborting the whole report. An owner restricts the query to that
    account. Strict mode lists once, propagates listing errors, and rejects
    changing page totals, missing entries, or duplicate IDs.
    """
    query = {} if owner is None else {"owner": owner}
    if strict:
        page = api.projects.query(limit=LIMIT, offset=0, **query)
        total = page.total
        projects = list(page)
        for offset in range(LIMIT, total, LIMIT):
            page = api.projects.query(limit=LIMIT, offset=offset, **query)
            if page.total != total:
                raise SbgError(message="Project listing changed during pagination")
            projects.extend(page)
        if len(projects) != total or len({p.id for p in projects}) != total:
            raise SbgError(message="Project listing was incomplete or contained duplicate IDs")
        return projects

    total = api.projects.query(limit=1, **query).total
    projects = []
    offset = 0
    while offset < total:
        projects.extend(_query_projects_resilient(api, offset, LIMIT, owner))
        offset += LIMIT

    return projects


def get_all_billing(api):
    """
    Get all billing groups the user has access to.
    """
    billings = []
    received = LIMIT
    billing_page = api.billing_groups.query(limit=LIMIT)
    billings.extend(billing_page)
    while received < billing_page.total:
        billing_page = api.billing_groups.query(limit=LIMIT, offset=received)
        billings.extend(billing_page)
        received += LIMIT

    return billings


def parse_config(profile):
    """
    Parse the config file and return the api object.
    """
    home = Path.home()
    config = configparser.ConfigParser()
    config.read(home / ".sevenbridges/credentials")
    api = Api(
        url=config[profile]["api_endpoint"],
        token=config[profile]["auth_token"],
        error_handlers=[rate_limit_sleeper, maintenance_sleeper],
    )

    return api


def bulk_export_files(api, files, volume, location, overwrite=True, copy_only=False):
    """
    Exports list of files to volume in bulk
    """

    chunk_size = 100  # Max legal bulk size for export is 100 items.
    final_responses = []

    def is_finished(response):
        return response in ["COMPLETED", "FAILED", "ABORTED"]

    def error_handling_after_completion(responses):
        errors = [
            s.resource.error.message for s in responses if s.resource.state == "FAILED"
        ]
        if errors:
            data = [
                s.resource.error if s.resource.state == "FAILED" else s.resource.result
                for s in responses
            ]
            raise Exception(
                "There were errors with bulk exporting.\n"
                + "\n".join([str(d) for d in data])
            )

    def error_handling_after_submission(responses):
        errors = [s.error.message for s in responses if not s.valid]
        if errors:
            data = [s for s in responses if not s.valid]

            raise Exception(
                "There were errors with bulk submission.\n"
                + "\n".join(
                    [
                        f"<Error: status={s.error.status}, code={s.error.code}>; "
                        f"{s.error.message}"
                        for s in data
                    ]
                )
            )

    # export files in batches of chunck_size files each
    for i in range(0, len(files), chunk_size):

        # setup list of dictionary with export requests
        exports = [
            {
                "file": f,
                "volume": volume,
                "location": location + "/" + f.name,
                "overwrite": overwrite,
            }
            for f in files[i : i + chunk_size]
        ]

        # initiate bulk export of batch and wait until finished
        responses = api.exports.bulk_submit(exports, copy_only=copy_only)

        # check for errors in bulk submission
        error_handling_after_submission(responses)

        # wait for bulk job to finish
        while not all(is_finished(s.resource.state) for s in responses):
            responses = api.exports.bulk_get([s.resource for s in responses])

        # check if each job finished successfully
        error_handling_after_completion(responses)

        final_responses.extend(responses)

        if len(final_responses) % 1000 == 0:
            print(f"Exported: {len(final_responses)} files")

    return final_responses


def parse_project(project):
    """
    Parse the project id or url and return just the id

    Inputs:
    - project: project id or url

    Returns:
    - project id in the format "user/project"
    """
    out_project = None

    # project can be None if a project is not required by a script
    if project is not None:

        project_split = project.split("/")
        if len(project_split) == 2:
            out_project = project_split[-2] + "/" + project_split[-1]
        elif len(project_split) > 2:
            # check if url contains "u/" which indicates the start of the project id
            if "u" in project_split:
                u_index = project_split.index("u")
                out_project = project_split[u_index + 1] + "/" + project_split[u_index + 2]
            else:
                raise ValueError(
                    f"ERROR: Project {project} is not in the correct format, please provide a project id in the format 'user/project' or a url containing 'u/' followed by the project id"
                )
        else:
            raise ValueError(
                f"ERROR: Project {project} is not in the correct format, please provide a project id in the format 'user/project' or a url containing 'u/' followed by the project id"
            )

    return out_project
