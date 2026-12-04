# GNPS / MassIVE - MHD Model Integration Framework

## Quickstart

If you have a python environment (>=3.12) on your local, you may use it or create a virtual one.

```bash
# uninstall previous versions
pip uninstall gnps-mhd-integration -y

# installed the latest version
pip install gnps-mhd-integration

gnps-mhd-cli --version
#gnps-mhd-cli, version v0.1.1
```

### Legacy study workflow (on test MHD server)

```bash
# Set parameter values
# Note: credential options are accepted by `download` but are currently not used,
# so private studies are not supported yet.
# Files will be stored on mhd-files folder by default
MSV_STUDY_ID=MSV000099141
# Empty MSV_SERVER_URL defaults to https://massive.ucsd.edu in the download and convert commands
MSV_SERVER_URL=<define it, such as https://massive.ucsd.edu, http://dev.massive.ucsd.edu:XXXX>
MSV_REST_API_USERNAME=<optional; currently not used, see note above>
MSV_REST_API_PASSWORD=<optional; currently not used, see note above>
MHD_API_TOKEN=<define it>


MHD_INPUT_DIR=mhd-files/$MSV_STUDY_ID/inputs
MHD_OUTPUT_DIR=mhd-files/$MSV_STUDY_ID/outputs
MHD_FILE_URL=$MSV_SERVER_URL/ProteoSAFe/DownloadResultFile?file=f.${MSV_STUDY_ID}%2Fccms_parameters%2F${MSV_STUDY_ID}.mhd.json
MHD_FILE_NAME=$MSV_STUDY_ID.mhd.json
ANNOUNCEMENT_FILE_NAME=$MSV_STUDY_ID.announcement.json
ANNOUNCEMENT_REASON="First release"
MHD_SERVER_URL=https://www.metabolomicshub.org/test/api/submission


mkdir -p $MHD_INPUT_DIR
mkdir -p $MHD_OUTPUT_DIR

################################################################
# Download legacy study inputs: params, study summary and PubMed summaries.
################################################################
gnps-mhd-cli download \
  --massive-server-url "$MSV_SERVER_URL" \
  --username "$MSV_REST_API_USERNAME" \
  --password "$MSV_REST_API_PASSWORD" \
  mhd-converter-input \
  --massive-study-id $MSV_STUDY_ID \
  --output-dir $MHD_INPUT_DIR

################################################################
# Verify the downloaded files
################################################################
ls -al $MHD_INPUT_DIR

################################################################
# Convert GNPS/MassIVE study metadata to MHD file
# Reads the downloaded inputs only. Ontology lookups may still need network
# access unless --ontology-lookup-db-path is given.
################################################################
gnps-mhd-cli convert to-mhd-legacy-file \
  --massive-study-id $MSV_STUDY_ID \
  --input-dir $MHD_INPUT_DIR \
  --output-dir $MHD_OUTPUT_DIR \
  --output-filename $MHD_FILE_NAME

################################################################
# Verify created mhd file and logs
################################################################
ls -al $MHD_OUTPUT_DIR

################################################################
# Validate MHD file
################################################################
gnps-mhd-cli validate mhd \
  --output-file-path "$MHD_OUTPUT_DIR/$MSV_STUDY_ID.mhd_errors.json" \
  "$MHD_OUTPUT_DIR/$MHD_FILE_NAME"

################################################################
# View MHD validation status and errors (if exist)
################################################################
cat $MHD_OUTPUT_DIR/$MSV_STUDY_ID.mhd_errors.json

################################################################
#***************************************************************
# * If there are errors, fix the dataset metadata and run again
#***************************************************************
################################################################

################################################################
# Create announcement file
################################################################
gnps-mhd-cli create announcement \
  --mhd-common-data-file-path $MHD_OUTPUT_DIR/$MHD_FILE_NAME \
  --target-mhd-common-data-file-url "$MHD_FILE_URL" \
  --output-dir "$MHD_OUTPUT_DIR" \
  --output-filename $ANNOUNCEMENT_FILE_NAME

ls -al $MHD_OUTPUT_DIR

################################################################
# Validate announcement file
################################################################

gnps-mhd-cli validate announcement \
  --output-file-path $MHD_OUTPUT_DIR/$MSV_STUDY_ID.announcement_errors.json \
  $MHD_OUTPUT_DIR/$ANNOUNCEMENT_FILE_NAME

################################################################
# View Announcement validation status and errors (if exist)
################################################################
cat $MHD_OUTPUT_DIR/$MSV_STUDY_ID.announcement_errors.json


################################################################
# After a study is public or its new revision:
# 1- Update MassIVE dataset metadata (release date, etc.),
# 2- Re-run all previous commands
# 3- Upload MHD and Announcement files on server
# 4- Make announcement with the following command
# Announcement will fail if $MHD_FILE_URL is not accessible.
################################################################
gnps-mhd-cli client \
  --mhd-server-url $MHD_SERVER_URL \
  announce \
  --dataset-repository-identifier $MSV_STUDY_ID \
  --mhd-id $MSV_STUDY_ID \
  --announcement-reason "$ANNOUNCEMENT_REASON" \
  --announcement-file-path $MHD_OUTPUT_DIR/$ANNOUNCEMENT_FILE_NAME \
  --api-token $MHD_API_TOKEN

```

## Development Environment

Development environment for linux or mac

```bash

# install python package manager uv
curl -LsSf https://astral.sh/uv/install.sh | sh

# add $HOME/.local/bin to your PATH, either restart your shell or run
PATH=$HOME/.local/bin:$PATH

# install git from https://git-scm.com/downloads
# Linux command
apt update; apt install git -y

# Mac command
# brew install git

# clone project from github
git clone https://github.com/MetabolomicsHub/gnps-mhd-integration.git

cd gnps-mhd-integration

# install python if it is not installed
uv python install 3.12

# install python dependencies
uv sync --group dev

# install pre-commit to check repository integrity and format checking
uv run pre-commit

# open your IDE (vscode, pycharm, etc.) and set python interpreter as .venv/bin/python

```

## Commandline Usage

Install the package (`pip install gnps-mhd-integration`) and run `gnps-mhd-cli <command> --help` for options.
The blocks below are the actual `--help` output of each command.

### `gnps-mhd-cli`

```text
Usage: gnps-mhd-cli [OPTIONS] COMMAND [ARGS]...

  GNPS / MassIVE - MHD Integration CLI with subcommands.

Options:
  --version   Show the version and exit.
  -h, --help  Show this message and exit.

Commands:
  client    utilities to communicate with MHD Server.
  convert   Convert GNPS / MassIVE metadata to MHD file formats.
  create    utilities to create and convert files (announcement file, etc.).
  download  Download study inputs and MHD files from GNPS / MassIVE.
  validate  utilities to validate MetabolomicsHub files.
```

### `gnps-mhd-cli download`

```text
Usage: gnps-mhd-cli download [OPTIONS] COMMAND [ARGS]...

  Download study inputs and MHD files from GNPS / MassIVE.

Options:
  --username TEXT            GNPS / MassIVE REST API username. If it is not
                             defined, MASSIVE_REST_API_USERNAME environment
                             variable will be used.
  --password TEXT            GNPS / MassIVE REST API password. If it is not
                             defined, MASSIVE_REST_API_PASSWORD environment
                             variable will be used.
  --massive-server-url TEXT  GNPS / MassIVE server URL to use for downloads.
                             If it is not defined, MASSIVE_REST_API_SERVER_URL
                             environment variable will be used.
  -h, --help                 Show this message and exit.

Commands:
  mhd-announcement-file  Download an MHD announcement file by accession.
  mhd-converter-input    Fetch a GNPS/MassIVE study params.xml and...
  mhd-file               Download an MHD model file by accession.
```

### `gnps-mhd-cli download mhd-converter-input`

```text
Usage: gnps-mhd-cli download mhd-converter-input [OPTIONS]

  Fetch a GNPS/MassIVE study params.xml and convert it to json.

  Args:
  massive_study_id (str): GNPS/MassIVE study id (e.g. MSV000099062)

Options:
  --massive-study-id TEXT  GNPS / MassIVE Study Id.  [required]
  --output-dir TEXT        Output directory for GNPS/MassIVE metadata file.
                           [default: outputs]
  --output-filename TEXT   Metadata json file converted from GNPS/MassIVE
                           params.xml file. Default is
                           <massive_study_id>.params.xml.json
  -h, --help               Show this message and exit.
```

### `gnps-mhd-cli convert`

```text
Usage: gnps-mhd-cli convert [OPTIONS] COMMAND [ARGS]...

  Convert GNPS / MassIVE metadata to MHD file formats.

Options:
  -h, --help  Show this message and exit.

Commands:
  to-mhd-legacy-file  Convert a study to the MHD legacy profile.
```

### `gnps-mhd-cli convert to-mhd-legacy-file`

```text
Usage: gnps-mhd-cli convert to-mhd-legacy-file [OPTIONS]

  Convert a study to the MHD legacy profile.

Options:
  --massive-study-id TEXT         GNPS / MassIVE Study Id.  [required]
  --input-dir TEXT                Input directory that contains analysis,
                                  metabolites, and files json files.
                                  [required]
  --output-dir TEXT               Output directory for MHD file  [default:
                                  outputs]
  --output-filename TEXT          MHD filename (e.g., MHD000001.mhd.json,
                                  MSV000001.mhd.json)
  --ontology-lookup-db-path TEXT  Ontology lookup database path
  --massive-server-url TEXT       MassIVE server base URL. Defaults to
                                  https://massive.ucsd.edu if not set.
  --log-file TEXT                 Path to write a conversion log. Defaults to
                                  <output-dir>/conversion.log.
  --verbose                       Write DEBUG logs and full exception
                                  tracebacks.
  -h, --help                      Show this message and exit.
```

### `gnps-mhd-cli validate`

```text
Usage: gnps-mhd-cli validate [OPTIONS] COMMAND [ARGS]...

  utilities to validate MetabolomicsHub files.

Options:
  -h, --help  Show this message and exit.

Commands:
  announcement  Validate MHD announcement file.
  mhd           Validate MHD model file.
```

### `gnps-mhd-cli validate mhd`

```text
Usage: gnps-mhd-cli validate mhd [OPTIONS] MHD_COMMON_DATA_FILE_PATH

  Validate MHD model file.

Options:
  --mhd-id TEXT            MHD Accession of dataset.
  --output-file-path TEXT  Validation output file path
  -h, --help               Show this message and exit.
```

### `gnps-mhd-cli validate announcement`

```text
Usage: gnps-mhd-cli validate announcement [OPTIONS] ANNOUNCEMENT_FILE_PATH

  Validate MHD announcement file.

Options:
  --mhd-id TEXT            MHD Accession of dataset.
  --output-file-path TEXT  Validation output file path
  -h, --help               Show this message and exit.
```

### `gnps-mhd-cli create`

```text
Usage: gnps-mhd-cli create [OPTIONS] COMMAND [ARGS]...

  utilities to create and convert files (announcement file, etc.).

Options:
  -h, --help  Show this message and exit.

Commands:
  announcement  Create announcement file from MHD data model file.
  neo4j-input   Create neo4j input file from MHD data model file.
  sdrf          Create SDRF file from MHD data model file.
```

### `gnps-mhd-cli create announcement`

```text
Usage: gnps-mhd-cli create announcement [OPTIONS]

  Create announcement file from MHD data model file.

Options:
  --output-dir TEXT               Output directory for MHD file  [default:
                                  outputs]
  --output-filename TEXT          MHD announcement filename (e.g.,
                                  MHD000001.announcement.json,
                                  ST000001.announcement.json)
  --mhd-id TEXT                   MHD Id
  --mhd-common-data-file-path TEXT
                                  MHD common data filepath  [required]
  --target-mhd-common-data-file-url TEXT
                                  Target URL of MHD common data file. If
                                  announcement file is shared with
                                  MetabolomicsHub, MetabolomicsHub will check
                                  the URL for accessibility  [required]
  -h, --help                      Show this message and exit.
```

### `gnps-mhd-cli client`

```text
Usage: gnps-mhd-cli client [OPTIONS] COMMAND [ARGS]...

  utilities to communicate with MHD Server.

Options:
  --mhd-server-url TEXT          MHD Server submission API URL. MHD_SERVER_URL
                                 is used when omitted.
  --mhd-server-api-version TEXT  MHD Server submission API version.
                                 MHD_SERVER_API_VERSION is used when omitted.
  -h, --help                     Show this message and exit.

Commands:
  announce             Send MHD announcement file to MetabolomicsHub server.
  api-token            Create and maintain MetabolomicsHub API token.
  fetch-mhd-accession  Returns MHD accession number for the repository...
  key-pair             Create and validate public private RSA key pair.
  signed-jwt           Create or view repository signed JWT token.
```
