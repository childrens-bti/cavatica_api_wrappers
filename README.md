<p align="left">

<a href="https://github.com/psf/black"><img alt="Code style: black" src="https://img.shields.io/badge/code%20style-black-000000.svg"></a>
</p>

# Cavatica API Wrapper Scripts

This repository contains Python wrapper scripts using the [Seven Bridges Python api](https://github.com/sbg/sevenbridges-python).

[Sevenbridges API docs](https://docs.sevenbridges.com/page/api)

## Installing and using this repo.

To use the scripts contained within this repo:

1. Clone this repo locally
2. Create config file (see below)
3. Install required Python libraries

```python
pip install -r requirements.txt
```

### Config file

Copied from https://github.com/sbg/sevenbridges-python

The $HOME/.sevenbridges/credentials file has a simple .ini file format, for example:

    [default]
    api_endpoint = https://api.sbgenomics.com/v2
    auth_token = <TOKEN_HERE>

    [cgc]
    api_endpoint = https://cgc-api.sbgenomics.com/v2
    auth_token = <TOKEN_HERE>

    [cavatica]
    api_endpoint = https://cavatica-api.sbgenomics.com/v2
    auth_token = <TOKEN_HERE>

### Generating a workflow config file

The `generate_config_file.py` script creates a prepopulated JSON configuration
for a cohort workflow from a CSV or TSV manifest hosted at GitHub. This is a workflow input
configuration file, not the Seven Bridges credentials file described above.
The script reads the cohort's `experimental_strategy` and `organism`, validates
that they are compatible with the selected CAVATICA app, and adds the project
and app IDs. For human cohorts, no reference files are added since those references
are defined by the app's default and suggested values; for mouse cohorts,
the standard reference files are added and incompatible tools are disabled.

The manifest must be provided as an HTTPS `raw.githubusercontent.com` URL,
contain data rows, and should include `organism` and
`experimental_strategy` columns. PDX manifests may include a `pdx` column (or
PDX-related metadata such as `composition`, `tumor_descriptor`, or
`sample_type`). The app ID must include its revision.

For private repositories, provide a GitHub token through the `GITHUB_TOKEN` or
`GH_TOKEN` environment variable. The token is sent in an HTTP authorization
header and should not be added to the manifest URL.

```bash
export GITHUB_TOKEN="$(gh auth token)"
python scripts/generate_config_file.py \
  --manifest https://raw.githubusercontent.com/childrens-bti/data-modeling/main/output-manifests/itt-1163_IDs_assigned.tsv \
  --app_id username/project/kfdrc_RNAseq_workflow/0 \
  --profile turbo \
  --output cohort_config.json
```

If `--output` is omitted, the script writes
`<manifest-stem>_config.json` in the current directory. A generated config
looks like this for a human cohort (the reference inputs depend on the app's
suggested values):

```json
{
  "project": "username/project",
  "app": "username/project/kfdrc_RNAseq_workflow/0",
  "experimental_strategy": "RNA-seq",
  "organism": "Homo sapiens",
  "reference_fasta": "reference.fa"
}
```

For a mouse cohort, the config also contains standard reference filenames and
sets `run_t1k`, `run_rmats`, and `run_fusions` to `false`. The generated JSON
can then be supplied to the workflow/task-generation process as its config
input.

If the manifest has CRAM inputs (a `file_format` of `CRAM` or a `.cram` file
name), pass `--cram-reference` with the filename of the FASTA the CRAMs were
created with. A CRAM can only be decoded with that exact FASTA, and its `.fai`
index must be in the project too. The value is written to the config as
`cram_reference`. The option is not needed when every CRAM row has a manifest
`cram_reference` value, must match those values when both are given, and is
rejected for manifests without CRAM inputs:

```bash
python scripts/generate_config_file.py \
  --manifest https://raw.githubusercontent.com/childrens-bti/data-modeling/main/output-manifests/<cohort>.tsv \
  --app_id username/project/kfdrc_RNAseq_workflow/0 \
  --cram-reference GRCh38.primary_assembly.genome.fa
```

For demonstrations or offline testing, `--demo` allows `--manifest` to be a
local TSV path:

```bash
python scripts/generate_config_file.py \
  --demo \
  --manifest /path/to/cohort_manifest.tsv \
  --app_id username/project/kfdrc_RNAseq_workflow/0
```

To view all options:

```bash
python scripts/generate_config_file.py -h
```

## Creating tasks from CWL workflows

The `create_task_from_wf_cwl.py` script creates draft tasks from either a TSV options file containing a CAVATICA app ID or one structured task-input JSON file. One task is created for each TSV row; JSON mode creates one task from the supplied object. The script does not upload the workflow or input data to the project, so those must be prepared separately.

### Generating Tasks

1. Create the project the workflow will be run in
1. Add the workflow to the project
1. Copy any reference and data files into the project
1. Prepare a TSV options file or structured task-input JSON
1. Run the script

### Script usage

To get a full list of inputs, run:
```bash
python scripts/create_task_from_wf_cwl.py -h
Usage: create_task_from_wf_cwl.py [OPTIONS]

  Create draft tasks from TSV options or one structured JSON input object.

Options:
  --profile TEXT            Profile to use from credentials file  [default:
                            cavatica]
  --out TEXT                Output files basename
  --options_file PATH       Path to options file
  --task-inputs-json FILE   JSON object containing inputs for one CAVATICA task
  -h, --help                Show this message and exit.
```

#### The Options File

The options file is a tsv file with column names corresponding to workflow inputs. It also requires an "app" column which is the app id for the app found in Cavatica; app ids will be in the form "project_creator/project_name/app_name/revision #". If an input is found in the options file, the values in that column will be used when creating draft tasks and will override any default or suggested values for that input. For example, if a workflow has an input `reference_fasta`, the values listed in the `reference_fasta` column in the input file will be used and the default value in the workflow will not. An optional `task_label` column is not a workflow input: its value is appended to the task name (`<app>_<date>_<output_basename>_<task_label>`) so tasks that share an `output_basename` can be told apart in CAVATICA. It must not contain a BAID, since `task_validator.py` reads BAIDs from task names.

Example options file

```bash
$ cat override.txt
vcf_file    output_basename app
BS_1234.vcf BS_1234_example_workflow_run  childrens-bti/dev/parse_vcf/0
BS_9876.vcf BS_9876_example_workflow_run  childrens-bti/dev/parse_vcf/0
```

#### Structured JSON inputs (TIRTL-seq)

Use `--task-inputs-json` when an upstream workflow helper has already generated structured CAVATICA inputs. The JSON must contain a non-empty `app` string identifying the CAVATICA app and a non-empty `output_basename`. For TIRTL-seq, `output_basename` is the plate's `Bioassay_ID`. The wrapper removes `app` before submitting the remaining values as workflow inputs. Like TSV mode, it rejects options not defined by the app and reports validation errors returned by CAVATICA with the draft task ID.

```bash
python scripts/create_task_from_wf_cwl.py \
  --profile cavatica \
  --task-inputs-json /path/to/aph17_cavatica_inputs.json \
  --out aph17
```

The script creates a draft task and then updates its output basename to `<Bioassay_ID>_<CAVATICA_TASK_ID>`. It writes the task ID to `aph17_task_ids.txt` and a credential-free task record to `aph17_options.tsv`, matching the existing TSV-mode output convention. The full input JSON is not copied because it may contain a MiXCR license.

Inspect the draft in CAVATICA before launching it. To launch it with the wrapper:

```bash
python scripts/run_tasks.py \
  --profile cavatica \
  --task_file aph17_task_ids.txt \
  --output_basename aph17
```

### Options files for cellranger-cwl

`scripts/make_cellranger_options.py` writes the options TSV for cellranger-cwl's `cellranger_count` app from a data-modeling manifest, so its `libraries`, `samples` and `fastqs` inputs are not written by hand. It makes one row (one task) per `library_pool_id`, the GEM well or Flex pool Cell Ranger processes in one run, from the manifest's 10x single-cell rows (`scRNA-Seq`, `snRNA-Seq`, `CITE-Seq`, `scTCR-Seq`, `scBCR-Seq`, `10x Flex GEX`):

- `libraries`: one `<type>:<FASTQ prefix>=<Bioassay_ID>` per FASTQ prefix, with the type from `experimental_strategy` and `library_type` (GEX → `gex`, ADT → `ab`, scTCR-Seq → `vdj_t`, scBCR-Seq → `vdj_b`); no Bioassay IDs in a Flex pool
- `samples` (Flex): one `<Bioassay_ID>=<probe barcode>[|...]` per Bioassay. In a pool with an antibody library, each GEX barcode is paired with its antibody barcode (`BC001+AB001`); a sample with several of each is paired by number (`BC001+AB001|BC002+AB002`)
- `fastqs`: the pool's FASTQ file names
- `task_label`: the `library_pool_id`, so each task is named `cellranger-count_<date>_<itt-id>_<library_pool_id>` (see above)
- `probe_set` (Flex): the probe set CSV named in the pool's `probe_set` column, as a CAVATICA file name (`.csv` is added when the value has no `.csv`, `.csv.gz` or `.csv.zst` extension), so a 10x probe set with custom probes added only needs its file uploaded to the project and named in the manifest
- the other references the pool needs, from the options below

```bash
python scripts/make_cellranger_options.py \
  --manifest https://raw.githubusercontent.com/<org>/<repo>/main/<itt-id>_IDs_assigned.tsv \
  --app <division>/<project>/cellranger-count/<revision> \
  --output-basename <itt-id> \
  --transcriptome refdata-gex-GRCh38-2024-A \
  --out params/<itt-id>_cellranger_options.tsv
```

`--feature-reference` and `--vdj-reference` are needed for pools with antibody or V(D)J libraries, and `--pool` limits the output to some `library_pool_id`s. Rows whose `file_format` is not FASTQ are left out. Local manifests require `--demo`.

It stops, before any task is created, on a pool the app would refuse:
- a pool that mixes Flex with other strategies, or a Flex pool with V(D)J libraries
- a FASTQ prefix with two library types or Bioassay IDs, or more than one Bioassay ID for one library type of a GEM well
- GEX and antibody libraries with different Bioassay IDs (both rows should be `CITE-Seq`), a V(D)J library with the GEX Bioassay ID, or TCR and BCR sharing one
- an antibody library without a GEX library
- Flex FASTQ prefixes of one library type that hold different samples (likely two pools sharing a `library_pool_id`), a Flex row without `probe_barcode_id`, or a pool whose rows name no or several probe sets
- Flex probe barcodes Cell Ranger 11 would refuse: a GEX row whose barcode isn't one GEX probe barcode (`BC001`, or a Flex v2 ID like `A-A01`), an antibody row whose barcode isn't `AB001`-style, one barcode for two samples, Flex v2 barcodes with an antibody library, or antibody barcodes the manifest doesn't pair unambiguously (a sample with no antibody barcode in an antibody pool, unequal numbers of GEX and antibody barcodes, or several with numbers that don't match)
- a reference a pool needs that is not given

Several samples in one GEM well (cell hashing, pooled donors) are not supported by the app; such a pool stops with "listed as both".

Commit the options TSV to `main` of the repository that holds the project's task inputs before validating: `task_validator.py` reads it from its GitHub main-branch URL.

## Validating created tasks against a manifest

Run `scripts/task_validator.py` after running `scripts/create_task_from_wf_cwl.py` and before launching the draft tasks. It compares BAIDs across the full cohort manifest, the workflow options file, and the created task names. Include the bioassay's BAID in `output_basename` when preparing task inputs so it appears in the task name, or give them in `samples` or `libraries` inputs (see below).

Pass the task ID file written by the creation script to `--task_file`. For example, if tasks were created with `--out cohort`, use `cohort_task_ids.txt`. Use the same credentials profile used to create the tasks.

By default, all tasks must have `DRAFT` status and both the manifest and options file must be HTTPS `raw.githubusercontent.com` URLs pointing to files on the `main` branch. All GitHub file inputs require `main`, including in demo mode. The manifest must contain a `Bioassay_ID` or `BAID` column. Repeated manifest BAIDs are counted once because one bioassay can have multiple input files.

Pass the raw GitHub URL for the options CSV/TSV used to create the tasks to the required `--options_file` parameter. The validator extracts complete BAIDs from `output_basename` using the same regex as task names. Prefixes, suffixes, and multiple BAIDs are supported, such as `rerun_BA_12345678_corrected` or `paired_BA_12345678_BA_ABCDEFGH`. Every basename must contain at least one BAID, and each options row requires a separate task with exactly the same set of BAIDs; their order does not matter. All extracted BAIDs must belong to the manifest.

Workflows that process several bioassays in one task can list them in `samples` or `libraries` inputs instead, for example cellranger-cwl's `cellranger_count`, whose `output_basename` is the data-modeling project ID: a Flex pool (`samples`, e.g. `BA_12345678=BC001,BA_ABCDEFGH=BC002`) or a GEX, CITE-seq or V(D)J run (`libraries`, e.g. `gex:W1_GEX=BA_12345678,vdj_t:W1_TCR=BA_ABCDEFGH`). When the options file has `samples` or `libraries` columns, a row's BAID set is every BAID in its `output_basename` and those columns, so `output_basename` need not contain one (e.g. `itt-1001`). A task's BAID set is likewise read from its name plus those of its `samples` and `libraries` inputs that the options file has as columns (so other workflows are checked exactly as before), so the validator also catches a task whose inputs list different bioassays than its options row. The manifest's `Bioassay_ID` or `BAID` values must still be individual BAIDs. Local options files require `--demo`, just like local manifests.

For paired workflows, two tumors can share the same normal across separate options rows and tasks. Each task must contain its row's complete pair; a normal appearing in another task does not satisfy a missing normal in this task. Repeated options rows with the same BAID set require one distinct task each and produce a duplicate-row warning when matched.

For a rerun of only part of the cohort, keep the full cohort manifest in `--manifest`, pass the updated rerun options file to `--options_file`, and pass the rerun task ID file to `--task_file`. If the options samples belong to the manifest and every options row has a matching task, a subset produces a warning and exits successfully. For example, one matching rerun task for a 37-sample cohort warns that 36 manifest samples are not included in this run. Options samples outside the manifest, missing tasks for options rows, and extra or mismatched tasks fail validation.

For a private GitHub repository, use your GitHub CLI token (run `gh auth login` first if needed):

```bash
export GITHUB_TOKEN="$(gh auth token)"
python scripts/task_validator.py \
  --profile turbo \
  --task_file cohort_task_ids.txt \
  --options_file https://raw.githubusercontent.com/owner/repo/main/cohort_options.tsv \
  --manifest https://raw.githubusercontent.com/childrens-bti/data-modeling/main/output-manifests/itt-1163_IDs_assigned.tsv
```

`GH_TOKEN` is also supported. The token is used for both GitHub inputs; public repositories do not require a token. Add `--demo` to allow local CSV/TSV manifest/options files and tasks with any status. GitHub inputs are also supported in demo mode:

```bash
python scripts/task_validator.py \
  --demo \
  --profile turbo \
  --task_file cohort_task_ids.txt \
  --options_file cohort_options.tsv \
  --manifest /path/to/cohort_manifest.tsv
```

The script prints a summary of matched BAIDs and options rows, plus all discrepancies: missing or unexpected BAIDs, missing/extra tasks for options rows, duplicate task IDs, task names without a BAID, and tasks that are not `DRAFT` (unless `--demo` is given). It also reports input, credentials, download, and task retrieval errors. Review and resolve reported problems before launching tasks.

For automation, the exit code and final output line identify the result:

| Result | Exit code | Final line |
| --- | --- | --- |
| Validation passes, including a matching rerun subset warning | `0` | `Validation passed.` |
| Validation finds discrepancies | `1` | `Validation failed.` |
| Validation cannot complete due to an input, usage, credentials, download, or API error | `2` | `Validation failed.` |

If runtime errors occur alongside discrepancies, exit code `2` takes precedence. Failed task fetches are reported while the remaining task IDs are still checked. `--help` prints usage without a validation result.

## Launching draft tasks

The Sevenbridges API separates creating tasks from launching them, so you can inspect draft tasks before running them. Use `scripts/run_tasks.py` with either `--task_id` or `--task_file` (one task ID per line). Blank lines and duplicate IDs are ignored. The script only launches drafts; it cannot create tasks.

Before launching anything, the script checks all input tasks. Existing `QUEUED` and `RUNNING` tasks from the input list count toward `--limit` (default: 50; a positive integer or `-1` for unlimited). After each status check, it launches more drafts to fill available slots without waiting for an entire batch to finish. The limit applies to tasks in the input list, not account-wide instance usage.

Completed task IDs are appended to `<output_basename>_completed.txt`; failed or aborted task IDs and launch failures are appended to `<output_basename>_failed.txt`. The default basename is `task_status`. Tasks already completed, failed, or aborted are also recorded, and other statuses are skipped. Results are flushed to disk as they are recorded. Each output file's existing IDs are loaded at startup so rerunning the script with the same basename does not append duplicate IDs to that file.

After a launch exception, the script fetches the remote task status because the launch may have succeeded despite the error. Queued or running tasks continue to count toward the limit and are monitored; completed tasks are recorded as completed. If the task is still a draft or has another unexpected status, or the status confirms failure or abortion after the exception, the command exits with code 1 after processing the remaining tasks. A launch that returns without starting the task also causes exit code 1. If the remote status cannot be fetched after a launch exception, the command immediately exits with an error for manual inspection, without marking that task failed or launching more tasks.

Keep the script running while tasks are active. It checks status every `--wait` minutes (default: 30; zero is allowed). Each active task has its own check counter, starting when this invocation begins monitoring it. The script exits with an error if any task remains unfinished after `--max_checks` checks (default: 24; minimum: 1), even if other tasks finish. Finishing on the last allowed check succeeds. Restarting the script starts new counters. The error lists the tasks that reached the limit for manual inspection; the script does not abort them.

```bash
$ python scripts/run_tasks.py -h
Usage: run_tasks.py [OPTIONS]

  Launch a single task using the task id or launch multiple tasks getting the
  task ids from input file. Task file is a file with task ids one per line.
  This will only launch draft tasks and cannot create tasks.

Options:
  --task_file TEXT            File with task ids
  --task_id TEXT              Task id
  --profile TEXT              Profile to use from credentials file  [default:
                              cavatica]
  --limit INTEGER             Limit queued and running tasks from the input
                              list; -1 means unlimited  [default: 50]
  --wait INTEGER RANGE        Time in minutes to wait between checking task
                              status  [default: 30; x>=0]
  --max_checks INTEGER RANGE  Maximum status checks per active task before it
                              must finish  [default: 24; x>=1]
  --output_basename TEXT      Base name for output files  [default:
                              task_status]
  -h, --help                  Show this message and exit.
```


## Adding metadata from manifest file

To add metadata to a file or list of files from a manifest, you will need a manifest file based on the templates found in the [manifest template repo](https://github.com/childrens-bti/manifest-template), the Cavatica project with files to add metadata to, and optionally a list of task ids that generated those files. The script will generate a metadata manifest that then must be manually uploaded to Cavatica to update the metadata.

The script attaches one manifest row to each file by its Bioassay ID, so after dropping file-level columns (file name, size, hash, lane, read pair, etc.) each `Bioassay_ID` must have one row; otherwise it stops and writes the conflicting rows to `Bioassay_ID_multiple_rows.tsv`. For 10x single-cell strategies (`CITE-Seq`, `10x Flex GEX`, `scRNA-Seq`, `snRNA-Seq`, `scTCR-Seq`, `scBCR-Seq`), one Bioassay can have several libraries or probe barcodes - a CITE-seq GEX and ADT library, a Flex sample with several probe barcodes or with GEX and antibody, a library and its top-ups (and, in older manifests, a V(D)J library entered once per chain). For these, library-level columns (`library_type`, `feature_type`, `chain_type`, `probe_barcode_id`, `library_selection`, `library_strand`, `library_construction`, `total_reads`, and the UMI, cell barcode and cDNA read structure columns) are merged into one row as their distinct values joined with `;` (e.g. `library_type` `ADT;GEX`). `target_cell_number` and `cell_entity`, which a submitter may fill on only some of a Bioassay's rows, take the Bioassay's value where blank; two different values still stop the script, as does any other difference. Empty cells and `NA` (how data-modeling writes missing values) both count as blank, so merged values leave them out. A merged `probe_barcode_id` (e.g. `AB001;BC001`) lists a Flex sample's barcodes but not which GEX and antibody barcodes were paired; that pairing is in the run's `config.csv` (`[samples]` section), which is published with the task but carries no Bioassay ID, so it gets no metadata.

### Steps to Add Metadata
1. Optionally create a file with task ids.
1. Run script to generate the metadata manifest
1. Navigate to the project page on Cavatica, click the `Files` tab
1. Click the 3 dots and select `Edit metadata with manifest
1. Navigate to and upload the metadata manifest file you just created

```bash
python scripts/add_metadata.py
Usage: add_metadata.py [OPTIONS]

  Add metadata to files on Cavatica

Options:
  --profile TEXT          Profile to use from credentials file  [default:
                          cavatica]
  --project TEXT          Project ID
  --task_file TEXT        File with task ids
  -m, --manifest TEXT     Input Manifest file
  -o, --output_file TEXT  Output filename
  --debug                 Print some debug messages
  -h, --help              Show this message and exit.
```

## Creating Projects with Tags

Use the **Cavatica Project Creation** issue form to request a new project.
Select any applicable **PI**, **Project**, and **Experimental_Strategy**
checkboxes, or select the standalone **dev** checkbox for a development project.
The selected labels become Cavatica project tags, preserving their
spelling and spaces. These fields are optional; unchecked options are ignored
and duplicate tags are included once. Existing issues without these fields
continue to create projects without tags.

The project-creation workflow passes the issue body to `scripts/create_project.py`,
which includes the tags when creating the project. To preview the inputs locally,
set `BODY` to the issue body and `URL` to the issue URL, then run:

```bash
python scripts/create_project.py --token "$CAVATICA_TOKEN"
```

The dry run prints the selected tags alongside the other project inputs. Add
`--run` to create the project and add its members.

## Adding Tags to Projects

Use `scripts/update_project_tags.py` to add tags to Cavatica projects from a
TSV file with `project` and `tag` columns. The `project` column accepts project
IDs or URLs. Separate multiple tags with commas in the `tag` column.
Tags can have internal spaces, such as `RNA sequencing`; leading and trailing
spaces are trimmed. Existing project tags are preserved, and duplicate tags
are skipped, including on repeated project rows or reruns of the same file.

Example `project_tags.tsv` (columns are separated by tabs):

```tsv
project	tag
username/project-one	cancer,RNA sequencing
https://cavatica.sbgenomics.com/u/username/project-two/	whole genome sequencing,harmonized
```

Run from the repository root:

```bash
python scripts/update_project_tags.py --tag_file project_tags.tsv
```

The credentials profile defaults to `cavatica`; use `--profile profile_name`
to select another profile. The script prints `Added tags to X projects` when
finished, counting each project once only if new tags were saved. Add `--verbose`
to print the tags added to each project.

## Generating a Projects Report

Use `generate_projects_report.py` to list the projects created by the selected
user, their members, and whether the expected users have administrator
permissions. Run it from the repository root after configuring your
Seven Bridges credentials:

```bash
python scripts/generate_projects_report.py --profile cavatica > report.txt
```

The profile defaults to `cavatica`, so `--profile` can be omitted when using
that profile. To view all available options:

```bash
python scripts/generate_projects_report.py -h
```

## Removing a User from Projects

Use `scripts/remove_user_from_projects.py` to remove a user's membership from
one project or from projects owned by selected accounts. It checks the results,
tries unresolved projects up to five times total, and prints a summary. Retries
wait 5, 10, 20, and 40 seconds; permission denials are reported without retries.
Owner selection is case-insensitive and queries only the selected accounts.
Each owner's projects are listed once before removals begin. Listing errors or
detected pagination inconsistencies stop the run before any users are removed.

Run these commands from the repository root after configuring your Seven
Bridges credentials. Replace `username` with the user to remove.

Remove the user from one project (a project URL also works):

```bash
python scripts/remove_user_from_projects.py --user username --project owner/project
```

Remove the user from all projects you can access under the listed owners:

```bash
python scripts/remove_user_from_projects.py --user username --project_creator owner1,owner2
```

Use either `--project` or `--project_creator`. The credentials profile defaults
to `cavatica`; add `--profile profile_name` to use another profile. The script
does not allow removing yourself or removing users from
`childrens-bti/childrens-bti-references`.

For help:

```bash
python scripts/remove_user_from_projects.py -h
```

## Other Scripts Usages

Most scripts in this repo are simple and provide usage and inputs by running them with the -h option.

```bash
python scripts/{script} -h
```

For example:
```bash
python scripts/run_tasks.py -h
```

See [Launching draft tasks](#launching-draft-tasks) for the current options and behavior.

## Monitoring Task Completions

Use `monitor_tasks.py` to report recently finished tasks (completed/failed), send a macOS notification, and write a JSON summary to `~/task_report.json`.

Lookback windows use Eastern time (`America/New_York`), including daylight saving
time: one hour from 9 AM until 6 PM, 72 hours on Monday before 9 AM to include weekend
tasks, and 24 hours otherwise. Query times and the JSON report timestamp use UTC.

To make the notification persistent, open "System Settings", open "Notifications", scroll down to "Script Editor", and change the "Alert Style" radio button to "Persistent".

### Run Manually

```bash
python scripts/monitor_tasks.py --profile cavatica
```

To view all options:

```bash
python scripts/monitor_tasks.py -h
```

### Run Hourly with Cron During Working Hours

1. Edit your crontab:

```bash
crontab -e
```

2. Add this line to run at the top of each hour from 8 AM to 5 PM, Monday-Friday:

```cron
0 8-17 * * 1-5 cd /path/to/cavatica_api_wrappers && /path/to/conda run -n my_env python scripts/monitor_tasks.py --profile cavatica >> /tmp/monitor_tasks.log 2>&1
```

Use a cron host configured for Eastern time to match the reporting windows.

Replace `/path/to/cavatica_api_wrappers` with the full path of this repo.
Replace `/path/to/conda` with the output from `whereis conda`.
Replace `my_env` with the name of the conda env used to run the scripts in this repo.

## Export Files from Cavatica

To export files, you will need a list of file ids on Cavatica, the name of the volume on Cavatica, and permission within Cavatica to export to that volume.

Note, Cavatica calls AWS buckets "volumes" rather than buckets and enforces shorter limits on volume namees. The volume name in Cavatica will not match the bucket name in AWS. You will need to look at the volumes you have access to at https://cavatica.sbgenomics.com/v

Exporting can only be done once, cannot be undone, and moving an exported file on AWS will mean the file is no longer useable on Cavatica. Slow down, take your time.

There are at least three ways to get file ids from Cavatica.
1. Manually from the url of the file.
1. Using the `get_files_by_task.py` script (most common)
1. Using the `find_all_exportable.py` script

The `export_file_by_id.py` script will export files from Cavatica. Authentication with AWS is handled through Cavatica, so you won't need any additional configuration.

The input file, provided by the `file_ids` option is a tsv file with two required columns: `file_name` and `file_id`.

Files can be exported to sub-prefixes within the bucket and prefix designated by the `volume` and `location` option. If the file_name contains `/`s, each slash will be a separate sub-prefix of the `location` option. For example, for the line `outputs/bob.txt 12345`, volume `--volume sicklera/my_test_volume`, and location `--location harmonized`; the file `bob.txt` will be exported to `harmonized/outputs/bob.txt` in the AWS bucket that `my_test_volume` corresponds to. If there are no `/`s in the file name, the file(s) will be exported to the prefix given by the `location` paramter.

** WARNING ** before running any export commands, have the command be reviewed by someone else to ensure the data are being exported to the correct bucket.

```bash
python scripts/export_file_by_id.py
Usage: export_file_by_id.py [OPTIONS]

  Take a task or a list of tasks and export the output data to an AWS bucket.
  All files will go to the same bucket/location.

Options:
  --file_ids TEXT  File with file ids  [required]
  --volume TEXT    username/volume_name of volume to export to.  [required]
  --profile TEXT   Profile to use from credentials file  [default: cavatica]
  --location TEXT  Bucket prefix to export data to (for example:
                   volume/folder/sub-folder)  [default: harmonized; required]
  --run            Run the export job
  --debug          Print some debug messages
  -h, --help       Show this message and exit.
```

### Getting file ids using `get_files_by_task.py`

The `get_files_by_task.py` script takes a file with a list of task ids such as ones created by the `run_tasks.py` script above. The output of this script is two tab separated columns file name and file id. You only need the second column for exporting.

```bash
python scripts/get_files_by_task.py
Usage: get_files_by_task.py [OPTIONS]

  Take a task or a list of tasks and find all output files.

Options:
  --task_file TEXT  File with task ids
  --task_id TEXT    Task id
  --profile TEXT    Profile to use from credentials file  [default: cavatica]
  --debug           Print some debug messages
  -h, --help        Show this message and exit
```

### Getting file ids using `find_all_exportable.py`

The `find_all_exportable.py` script will scan an input project for all files that haven't been exported. One current limitation of the Cavatica API is that files from DRS appear as if they exist only on Cavatica like non-exported files even though they are not exportable. These will have to be manually removed from the output. The output of this script is three tab separated columns: file name, file id, and created date.

```bash
python scripts/find_all_exportable.py
Usage: find_all_exportable.py [OPTIONS]

  Find a file in a project

Options:
  --project TEXT  Project ID
  --profile TEXT  Profile to use from credentials file  [default: cavatica]
  -h, --help      Show this message and exit
```

### Bulk Import Files from S3 Using `bulk_import.py`

The `bulk_import.py` script bulk‑imports files from an S3‑backed Cavatica volume into a specified Cavatica project. It accepts either a text file containing one S3 object key per line or a CSV/TSV manifest. Manifest input combines the `aws_s3_path` and `file_name` columns into the S3 object keys used for import. Do not provide both input types.

The script batches imports in groups of 100 (the API limit). By default, it runs in `dry‑run` mode and does not submit any imports unless the `--run` flag is provided. S3 object keys are file paths within the volume, not AWS credentials or access keys.

Example AWS CLI command:
```bash
aws s3api list-objects-v2 --bucket <S3_BUCKET_NAME> --prefix <PREFIX_PATH>/ --profile <AWS_PROFILE> --query 'Contents[].Key' --output text | tr '\t' '\n' | grep -E 'file_pattern' > <OUTPUT_KEYS_FILE>.txt
```

Use `--s3-keys-file` for the text-file workflow or `--manifest` for a CSV/TSV manifest. For example:

```bash
python scripts/bulk_import.py \
  --project username/my-project \
  --volume username/my-volume \
  --manifest manifests/import_manifest.tsv \
  --profile cavatica \
  --run
```

```bash
python scripts/bulk_import.py
Usage: bulk_import.py [OPTIONS]

  Bulk import files from an S3-backed Cavatica volume into a Cavatica project.

Options:
  --project TEXT
      Destination Cavatica project (e.g. childrens-bti/cavatica-bulk-import-dev)
      [required]
  --volume TEXT
      Cavatica volume name associated with the S3 bucket
      [required]
  --s3-keys-file PATH
      Text file containing S3 object keys (file paths)
  --manifest PATH
      CSV or TSV manifest containing `aws_s3_path` and `file_name` columns
  --profile TEXT
      Profile to use from credentials file
      [default: cavatica]
  --run
  -h, --help Show this message and exit.
```

## Running Unit tests

```bash
python -m unittest discover -s scripts
```

## Import Files from a Manifest (Deprecated)

`scripts/deprecated/import_from_manifest.sh` is the legacy manifest-import workflow. It is deprecated because manifests generated by the data-modeling repository have been updated; use `bulk_import.py` with `--manifest` for the current workflow. The legacy script remains available as a starting point for other use cases.

The legacy script searches an AWS S3 bucket for keys matching the pattern in column 6 of the reviewed manifest, excludes `.md5` files, and passes the matching keys to `bulk_import.py` for submission. It only supports AWS-backed volumes and requires the source bucket and Cavatica volume to be configured.

Requirements:
- AWS CLI configured with access to the source S3 bucket
- A valid Cavatica profile (for example, `cavatica`)
- A reviewed manifest file where column 6 contains the key pattern(s) to match
- A destination Cavatica project and import volume you can copy from

```bash
bash scripts/deprecated/import_from_manifest.sh \
  -a <aws_bucket_name> \
  -c <cavatica_profile> \
  -m <manifest_file> \
  -p <project_id> \
  -v <volume_name>
```

Example:

```bash
bash scripts/deprecated/import_from_manifest.sh \
  -a my-source-bucket \
  -c cavatica \
  -m manifests/import_manifest.tsv \
  -p username/my-project \
  -v username/my-volume
```
