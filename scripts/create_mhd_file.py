import json
import logging
import pathlib
from pathlib import Path
from time import sleep

import jsonschema
from mhd_model.convertors.announcement.convertor import create_announcement_file
from mhd_model.convertors.sdrf.mhd2sdrf import create_sdrf_files
from mhd_model.domain_utils import get_file_hashes
from mhd_model.validation import (
    validate_announcement_file,
    validate_mhd_model,
)

from gnps2mhd.config import Gnps2MhdConfiguration
from gnps2mhd.convertor_factory import Gnps2MhdConvertorFactory
from gnps2mhd.logging_utils import configure_logging

logger = logging.getLogger(__name__)


def convert_massive_study_to_mhd_legacy(
    massive_study_id: str,
    gnps2mhd_config: None | Gnps2MhdConfiguration = None,
    working_dir: None | Path = None,
    skip_existing: bool = False,
) -> tuple[bool, dict[str, list[jsonschema.ValidationError]]]:
    if not gnps2mhd_config:
        gnps2mhd_config = Gnps2MhdConfiguration()

    factory = Gnps2MhdConvertorFactory()
    convertor = factory.get_convertor(
        target_mhd_model_schema_uri=gnps2mhd_config.target_mhd_model_schema_uri,
        target_mhd_model_profile_uri=gnps2mhd_config.target_mhd_model_profile_uri,
    )
    if not working_dir:
        working_dir = Path("tests")
    mhd_output_root_path = working_dir / Path("mhd_dataset/legacy")
    mhd_output_root_path.mkdir(exist_ok=True, parents=True)
    mhd_input_root_path = working_dir / Path("gnps_dataset")
    mhd_input_root_path.mkdir(exist_ok=True, parents=True)
    mhd_output_filename = f"{massive_study_id}.mhd.json"
    mhd_file_path = mhd_output_root_path / Path(mhd_output_filename)
    if skip_existing and mhd_file_path.exists():
        logger.info("MHD file already exists: %s", mhd_file_path)
        return True, {}
    input_file_path = mhd_input_root_path / Path(f"{massive_study_id}.params.xml.json")
    sleep(5)
    convertor.convert(
        repository_name="GNPS / MassIVE",
        repository_identifier=massive_study_id,
        mhd_identifier=None,
        mhd_output_folder_path=mhd_output_root_path,
        mhd_output_filename=mhd_output_filename,
        input_file_path=input_file_path,
        massive_input_folder_path=".outputs/gnps_dataset",
    )
    params_json = {}
    if not mhd_file_path.exists():
        logger.error("MHD file not found: %s", mhd_file_path)
        return False, {}
    params_json = json.loads(input_file_path.read_text())
    massive_volume = params_json.get("massive_volume", "v10")
    mhd_file_url = f"https://massive-ftp.ucsd.edu/{massive_volume}/{massive_study_id}/mhd/{mhd_output_filename}"
    massive_download_url = "https://massive.ucsd.edu/ProteoSAFe/DownloadResultFile"
    mhd_file_url = f"{massive_download_url}?file=f.{massive_study_id}%2Fccms_parameters%2F{massive_study_id}.mhd.json"
    mhd_file_path = f"{mhd_output_root_path}/{massive_study_id}.mhd.json"
    announcement_file_path = (
        f"{mhd_output_root_path}/{massive_study_id}.announcement.json"
    )

    file_bytes = pathlib.Path(mhd_file_path).read_bytes()
    mhd_metadata_file_hashes = get_file_hashes(file_bytes)
    mhd_file = json.loads(file_bytes)
    file_bytes = None
    create_announcement_file(
        mhd_file=mhd_file,
        mhd_file_url=mhd_file_url,
        mhd_metadata_file_hashes=mhd_metadata_file_hashes,
        announcement_file_path=announcement_file_path,
    )
    sdrf_file_root_path = pathlib.Path(mhd_output_root_path)

    create_sdrf_files(str(mhd_file_path), sdrf_file_root_path)

    mhd_errors = validate_mhd_model(mhd_file_path=mhd_file_path)

    announcement_errors = validate_announcement_file(
        announcement_file_path=announcement_file_path
    )

    for errors in (mhd_errors, announcement_errors):
        for item in errors or []:
            logger.error(item)


logger = logging.getLogger(__name__)

if __name__ == "__main__":
    configure_logging()
    # study_ids = [
    #     "MSV000100766",
    #     "MSV000099201",
    #     "MSV000099062",
    #     "MSV000099183",
    #     "MSV000099175",
    #     "MSV000099174",
    #     "MSV000099152",
    #     "MSV000099141",
    # ]
    # study_ids = [
    #     "MSV000101188",
    #     "MSV000100766",
    #     "MSV000100661",
    #     "MSV000100658",
    #     "MSV000100550",
    #     "MSV000100485",
    #     "MSV000100430",
    #     "MSV000099935",
    #     "MSV000099925",
    #     "MSV000099686",
    #     "MSV000099510",
    #     "MSV000099462",
    #     "MSV000099461",
    #     "MSV000099460",
    #     "MSV000099454",
    #     "MSV000099428",
    #     "MSV000099396",
    #     "MSV000099311",
    #     "MSV000099127",
    #     "MSV000099124",
    #     "MSV000099120",
    #     "MSV000099097",
    #     "MSV000099020",
    #     "MSV000098934",
    # ]
    study_ids = ["MSV000100766"]
    # study_ids = [x.strip() for x in Path("inputs.tsv").read_text().splitlines()]
    gnps2mhd_config = Gnps2MhdConfiguration()
    working_dir = Path(".outputs")
    working_dir.mkdir(exist_ok=True, parents=True)
    for study_id in study_ids:
        convert_massive_study_to_mhd_legacy(
            study_id, gnps2mhd_config, working_dir=working_dir, skip_existing=False
        )
