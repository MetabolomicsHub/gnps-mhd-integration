from mhd_model.model.definitions import (
    MHD_MODEL_V1_0_DEFAULT_SCHEMA_NAME,
    MHD_MODEL_V1_0_LEGACY_PROFILE_NAME,
)
from pydantic import BaseModel


class Gnps2MhdConfiguration(BaseModel):
    target_mhd_model_schema_uri: str = MHD_MODEL_V1_0_DEFAULT_SCHEMA_NAME
    target_mhd_model_profile_uri: str = MHD_MODEL_V1_0_LEGACY_PROFILE_NAME
    study_http_base_url: str = "https://massive.ucsd.edu/ProteoSAFe/DownloadResultFile?forceDownload=true&file=f."
    default_dataset_license_url: str = (
        "https://creativecommons.org/publicdomain/zero/1.0/"
    )
    default_dataset_license: str = "CC0 1.0 Universal"

    default_massive_server_base_url: str = "https://massive.ucsd.edu"
    default_massive_server_username: str = ""
    default_massive_server_password: str = ""


gnps2mhd_config = Gnps2MhdConfiguration()
