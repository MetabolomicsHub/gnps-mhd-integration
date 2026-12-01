import json
import logging
import warnings
from pathlib import Path

import click

from gnps2mhd.v1_0.utils import fetch_massive_metadata_file

warnings.filterwarnings("ignore", category=UserWarning)

logger = logging.getLogger(__name__)


@click.command(name="mhd-converter-input", no_args_is_help=True)
@click.option(
    "--massive-study-id",
    required=True,
    help="GNPS / MassIVE Study Id.",
)
@click.option(
    "--output-dir",
    default="outputs",
    show_default=True,
    help="Output directory for GNPS/MassIVE metadata file.",
)
@click.option(
    "--output-filename",
    default=None,
    show_default=True,
    help="Metadata json file converted from GNPS/MassIVE params.xml file."
    " Default is <massive_study_id>.params.xml.json",
)
@click.pass_context
def download_mhd_input_task(
    ctx: click.Context,
    massive_study_id: str,
    output_dir: str,
    output_filename: str | None,
):
    """Fetch a GNPS/MassIVE study params.xml and convert it to json.

    \b
    Args:
    massive_study_id (str): GNPS/MassIVE study id (e.g. MSV000099062)
    """
    context = ctx.parent.obj if ctx.parent and ctx.parent.obj else {}
    massive_server_url = context.get("massive_server_url")
    mhd_output_root_path = Path(output_dir)
    mhd_output_root_path.mkdir(exist_ok=True, parents=True)
    data = fetch_massive_metadata_file(
        massive_study_id, cache_root_path=output_dir, server_url=massive_server_url
    )
    if not data:
        click.echo(f"{massive_study_id} failed.")
        ctx.exit(1)
    output_file_path = mhd_output_root_path / (
        output_filename or f"{massive_study_id}.params.xml.json"
    )
    with output_file_path.open("w") as f:
        json.dump(data, f, indent=4)
    click.echo(f"{massive_study_id} is downloaded and saved as {output_file_path}.")


if __name__ == "__main__":
    download_mhd_input_task(["MSV000099062"])
