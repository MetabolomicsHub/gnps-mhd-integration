from pathlib import Path

from mhd_model.convertors.mhd.convertor import BaseMhdConvertor
from mhd_model.model.v1_0.dataset.profiles.legacy.profile import (
    MhDatasetLegacyProfile_v1_0,
)
from mhd_model.shared.model import Revision
from mhd_model.shared.validation.utils import select_cv_term_helper

from gnps2mhd.config import (
    Gnps2MhdConfiguration,
)
from gnps2mhd.v1_0.builder import (
    MhdDatasetBuilder_v1_0,
)

# class LegacyProfileV01Convertor(BaseMhdConvertor):
#     def __init__(
#         self,
#         target_mhd_model_schema_uri: str,
#         target_mhd_model_profile_uri: str,
#     ):
#         self.target_mhd_model_schema_uri = target_mhd_model_schema_uri
#         self.target_mhd_model_profile_uri = target_mhd_model_profile_uri

#     def convert(
#         self,
#         repository_name: str,
#         repository_identifier: str,
#         mhd_identifier: None | str,
#         mhd_output_folder_path: Path,
#         mhd_output_filename: None | str,
#         repository_revision: None | Revision = None,
#         input_file_path: None | str = None,
#         **kwargs,
#     ):
#         mhd_output_path = mhd_output_folder_path / Path(mhd_output_filename)
#         mhd_dataset_builder = MhdLegacyDatasetBuilder()
#         mhd_dataset_builder.build(
#             mhd_id=mhd_identifier,
#             mhd_output_path=mhd_output_path,
#             massive_study_id=repository_identifier,
#             target_mhd_model_schema_uri=self.target_mhd_model_schema_uri,
#             target_mhd_model_profile_uri=self.target_mhd_model_profile_uri,
#             config=gnps2mhd_config,
#             revision=repository_revision,
#             repository_name=repository_name,
#             input_file_path=input_file_path,
#             **kwargs,
#         )


class LegacyProfileV1_0_Convertor(BaseMhdConvertor):
    def convert(
        self,
        *,
        repository_name: str,
        repository_identifier: str,
        mhd_identifier: None | str,
        mhd_output_folder_path: Path,
        repository_revision: None | Revision = None,
        ontology_lookup_db_path: None | str = None,
        ontology_lookup_service_url: None | str = None,
        massive_input_folder_path: None | str = None,
        config: None | Gnps2MhdConfiguration = None,
        **kwargs,
    ):
        cv_term_helper = select_cv_term_helper(
            db_path=ontology_lookup_db_path,
            ontology_lookup_service_url=ontology_lookup_service_url,
        )
        if not config:
            config = Gnps2MhdConfiguration()

        mhd_dataset_builder = MhdDatasetBuilder_v1_0[MhDatasetLegacyProfile_v1_0]()
        mhd_dataset_builder.build(
            massive_study_id=repository_identifier,
            mhd_id=None,
            massive_input_folder_path=massive_input_folder_path,
            mhd_output_path=mhd_output_folder_path,
            config=config,
            revision=repository_revision,
            cv_term_helper=cv_term_helper,
            ontology_lookup_db_path=ontology_lookup_db_path,
            **kwargs,
        )
