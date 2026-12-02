import os
import sys

import click

from gnps2mhd.commands.download.download_announcement_file import (
    download_mhd_announcement_file_task,
)
from gnps2mhd.commands.download.download_mhd_file import download_mhd_file_task
from gnps2mhd.commands.download.download_mhd_input import download_mhd_input_task
from gnps2mhd.config import Gnps2MhdConfiguration


@click.group(name="download", context_settings={"help_option_names": ["-h", "--help"]})
@click.option(
    "--username",
    default=None,
    help="GNPS / MassIVE REST API username. "
    "If it is not defined, MASSIVE_REST_API_USERNAME environment variable will be used.",
)
@click.option(
    "--password",
    default=None,
    help="GNPS / MassIVE REST API password. "
    "If it is not defined, MASSIVE_REST_API_PASSWORD environment variable will be used.",
)
@click.option(
    "--massive-server-url",
    default=None,
    help="GNPS / MassIVE server URL to use for downloads. "
    "If it is not defined, MASSIVE_REST_API_SERVER_URL environment variable will be used.",
)
@click.pass_context
def download_group(ctx, username, password, massive_server_url):
    """Download study inputs and MHD files from GNPS / MassIVE."""
    ctx.ensure_object(dict)
    if not username:
        username = os.environ.get("MASSIVE_REST_API_USERNAME", None)
    if not password:
        password = os.environ.get("MASSIVE_REST_API_PASSWORD", None)
    gnps2mhd_config = Gnps2MhdConfiguration()
    if not massive_server_url:
        massive_server_url = os.environ.get("MASSIVE_REST_API_SERVER_URL", None)
        if not massive_server_url:
            massive_server_url = gnps2mhd_config.default_massive_server_base_url
            click.echo(
                f"massive-server-url is not defined. '{massive_server_url}' will be used."
            )
    ctx.obj["username"] = username or gnps2mhd_config.default_massive_server_username
    ctx.obj["password"] = password or gnps2mhd_config.default_massive_server_password
    ctx.obj["massive_server_url"] = massive_server_url


download_group.add_command(download_mhd_input_task)
download_group.add_command(download_mhd_file_task)
download_group.add_command(download_mhd_announcement_file_task)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        download_group(["--help"])
    else:
        download_group()
