import datetime
import logging
from pathlib import Path
from typing import Any, Literal, TypeVar, get_args

import dateutil
from bs4 import BeautifulSoup
from email_validator import validate_email
from mhd_model.cv_mapping.cv_term_suggestion import CvTermSuggestion
from mhd_model.model.definitions import (
    MHD_MODEL_PROFILE_SCHEMA_MAP,
    MHD_MODEL_V0_1_LEGACY_PROFILE_NAME,
    MHD_MODEL_V1_0_DEFAULT_SCHEMA_NAME,
    MHD_MODEL_V1_0_LEGACY_PROFILE_NAME,
)
from mhd_model.model.v1_0.dataset.profiles.base import graph_nodes as mhd_domain
from mhd_model.model.v1_0.dataset.profiles.base.profile import (
    MhDatasetBaseProfile_v1_0,
)
from mhd_model.model.v1_0.rules.managed_cv_terms import (
    COMMON_ASSAY_TYPES,
    COMMON_CHARACTERISTIC_DEFINITIONS,
    COMMON_MEASUREMENT_TYPES,
    COMMON_MISSING_DATA_TERMS,
    COMMON_OMICS_TYPES,
    COMMON_PARAMETER_DEFINITIONS,
    COMMON_PROTOCOLS,
    COMMON_TECHNOLOGY_TYPES,
    MISSING_PUBLICATION_REASON,
)
from mhd_model.shared.base import CvTerm, KeyValue, UnitCvTerm
from mhd_model.shared.dataset_builder import BaseMhDatasetProfile, MhDatasetBuilder
from mhd_model.shared.validation.cv_term_helper import BaseCvTermHelper
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_snake

from gnps2mhd.config import Gnps2MhdConfiguration
from gnps2mhd.v1_0 import definitions
from gnps2mhd.v1_0.definitions import (
    DATA_FILE_EXTENSIONS_TO_SKIP,
    FILE_EXTENSIONS,
    InvalidDatasetInput,
    UnsupportedDataset,
    get_urn,
)
from gnps2mhd.v1_0.utils import (
    fetch_massive_metadata_file,
    fetch_massive_study_summary,
    fetch_pubmed_summary,
    get_summary_publications,
)

logger = logging.getLogger(__name__)


def derive_massive_dates(
    summary: dict[str, Any],
) -> tuple[datetime.datetime | None, datetime.datetime | None]:
    """Derive (submission_date, public_release_date) from a MassIVE summary.

    The submission date is ``createdMillis`` (ms since epoch) as a timezone-aware
    UTC datetime. The public release date is the same value only when
    ``privacy`` is "Public" (case-insensitive); otherwise None. Invalid or
    missing ``createdMillis`` yields (None, None).
    """
    created_ms = (summary or {}).get("createdMillis")
    try:
        submission_date = datetime.datetime.fromtimestamp(
            float(created_ms) / 1000, tz=datetime.UTC
        )
    except (TypeError, ValueError, OverflowError, OSError):
        logger.warning(
            "Created time ms is not valid: %s. "
            "Submission and public release dates will not be defined.",
            created_ms,
        )
        return None, None
    privacy = summary.get("privacy")
    is_public = isinstance(privacy, str) and privacy.strip().lower() == "public"
    return submission_date, submission_date if is_public else None


T = TypeVar("T", bound=MhDatasetBaseProfile_v1_0)


class BuildContext[T: MhDatasetBaseProfile_v1_0](BaseModel):
    """Hold the inputs and working objects shared across one dataset build.

    The context keeps MassIVE metadata, configuration, ontology helpers, and the
    in-progress MHD study and dataset builder available to the build steps.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)
    massive_study_id: str
    mhd_id: None | str
    cv_term_suggestion: CvTermSuggestion
    cv_term_helper: BaseCvTermHelper
    config: Gnps2MhdConfiguration
    mhd_builder: MhDatasetBuilder[T]
    dataset: T
    massive_data: dict[str, Any]
    mhd_study: mhd_domain.Study
    massive_volume: None | str = None
    massive_input_folder_path: None | str | Path = None


class MhdDatasetBuilder_v1_0[T: MhDatasetBaseProfile_v1_0]:
    """Build an MHD dataset profile from a GNPS/MassIVE study.

    The builder loads study metadata, creates the profile's graph nodes and
    relationships, and writes the completed dataset as JSON.
    """

    def convert_to_cv_term_with_mapping(
        self, group: str, val: str | dict, cv_term_suggestion: CvTermSuggestion
    ) -> CvTerm:
        """Convert a metadata value to a vocabulary term using suggestions.

        A string becomes a name-only term; a mapping may provide ``term``,
        ``termSource``, and ``termAccession``. If no suggestion matches, the
        supplied label is retained and its source and accession are cleared.

        Args:
            group: Vocabulary group used to find a suggested term.
            val: Raw label or term mapping from the source metadata.
            cv_term_suggestion: Service used to match the term to a vocabulary.

        Returns:
            The matched vocabulary term, a name-only term, or an empty term.
        """
        if not val:
            return CvTerm()
        if isinstance(val, str):
            cv_term = CvTerm(name=val)
        else:
            cv_term = CvTerm(
                name=val.get("term") or "",
                source=val.get("termSource") or "",
                accession=val.get("termAccession") or "",
            )
        if not cv_term.name:
            return CvTerm()
        match = cv_term_suggestion.match_cv_term(cv_term=cv_term, group=group)
        if match:
            return match
        cv_term.accession = ""
        cv_term.source = ""
        return cv_term

    def build(
        self,
        *,
        massive_study_id: str,
        mhd_id: None | str,
        massive_input_folder_path: str | Path,
        mhd_output_path: Path,
        config: Gnps2MhdConfiguration,
        cv_term_helper: None | BaseCvTermHelper = None,
        ontology_lookup_db_path: None | str = None,
        group_cv_mapping: None | dict[str, list[str]] = None,
        **kwargs,
    ) -> T:
        """Build and save an MHD dataset for a MassIVE study.

        Loads the study's params and summary, creates its study, assay,
        publication, people, protocol, characteristic, and file records, then
        serializes the resulting profile under ``mhd_output_path``.

        Args:
            massive_study_id: GNPS/MassIVE accession for the source study.
            mhd_id: Optional MHD identifier to assign to the dataset and study.
            massive_input_folder_path: Folder used to load or cache source files.
            mhd_output_path: Directory where the MHD JSON file is written.
            config: Target profile and schema settings and default license.
            cv_term_helper: Optional vocabulary lookup helper.
            ontology_lookup_db_path: Optional local ontology lookup database.
            group_cv_mapping: Optional vocabulary lists keyed by term group.
            **kwargs: Supports ``mhd_output_filename`` to override the output
                filename; other keyword arguments are ignored.

        Returns:
            The built dataset profile.

        Raises:
            TypeError: If the input folder does not exist.
            InvalidDatasetInput: If required MassIVE metadata cannot be loaded.
            UnsupportedDataset: If the requested profile is unsupported.
        """
        #####################################################################################
        # Load json files in input folder
        #####################################################################################
        if isinstance(massive_input_folder_path, str):
            massive_input_folder_path = Path(massive_input_folder_path)

        if massive_input_folder_path and not massive_input_folder_path.exists():
            raise TypeError("MassIVE study input folder does not exist")

        massive_data: dict[Literal["params", "summary"], Any] = {}
        massive_data["params"] = fetch_massive_metadata_file(
            massive_study_id,
            cache_root_path=massive_input_folder_path,
            server_url=config.default_massive_server_base_url,
        )
        if (
            massive_input_folder_path
            and not (
                massive_input_folder_path / f"{massive_study_id}.summary.json"
            ).exists()
        ):
            logger.warning(
                "%s.summary.json not found in input folder %s. "
                "Fetching study summary from the network. Run "
                "'download mhd-converter-input' first for offline conversion.",
                massive_study_id,
                massive_input_folder_path,
            )
        massive_data["summary"] = fetch_massive_study_summary(
            massive_study_id,
            cache_root_path=massive_input_folder_path,
            server_url=config.default_massive_server_base_url,
        )
        params = massive_data["params"]
        summary = massive_data["summary"]

        if not params:
            raise InvalidDatasetInput(
                f"Failed to load MassIVE params.xml for study {massive_study_id}"
            )
        if not summary:
            raise InvalidDatasetInput(f"Failed to get study summary {massive_study_id}")
        massive_volume = params.get("massive_volume", "")
        #####################################################################################
        # Select ontology term helper and suggestion service
        #####################################################################################
        cv_term_suggestion = CvTermSuggestion(
            ontology_lookup_file_path=ontology_lookup_db_path,
            group_cv_maps=group_cv_mapping,
        )
        if cv_term_helper:
            cv_term_suggestion.cv_term_helper = cv_term_helper
        else:
            cv_term_helper = cv_term_suggestion.cv_term_helper

        repository_name = definitions.REPOSITORY_NAME

        #####################################################################################
        # Create a dataset builder
        dataset = self.create_dataset(
            massive_study_id=massive_study_id,
            mhd_id=mhd_id,
            massive_data=massive_data,
            repository_name=repository_name,
            target_mhd_model_profile_uri=config.target_mhd_model_profile_uri,
            target_mhd_model_schema_uri=config.target_mhd_model_schema_uri,
        )

        mhd_builder = MhDatasetBuilder[T](
            dataset=dataset, cv_term_helper=cv_term_helper
        )
        #####################################################################################
        # Create data-provider node
        #####################################################################################
        dataset_provider = self.create_data_provider(repository_name)

        #####################################################################################
        # Create study node with basic properties
        # protocols and links will be defined after initial creation.
        #####################################################################################
        mhd_study = self.create_study(
            mhd_builder=mhd_builder,
            massive_data=massive_data,
            massive_study_id=massive_study_id,
            dataset_provider=dataset_provider,
            mhd_id=mhd_id,
            config=config,
        )

        #####################################################################################
        # Create build context for further methods
        #####################################################################################

        build_context = BuildContext(
            massive_study_id=massive_study_id,
            mhd_id=mhd_id,
            dataset=dataset,
            config=config,
            massive_data=massive_data,
            cv_term_suggestion=cv_term_suggestion,
            cv_term_helper=cv_term_helper,
            mhd_study=mhd_study,
            mhd_builder=mhd_builder,
            massive_volume=massive_volume,
            massive_input_folder_path=massive_input_folder_path,
        )

        # #####################################################################################
        # Create characteristic definition - organism
        # Others will be undefined: organism part, disease, cell type
        # #####################################################################################
        self.create_subject_characteristics(build_context)

        # #####################################################################################
        # Create keywords and omics type
        # #####################################################################################
        omics_type_cv_term = self.create_keywords(build_context)

        #####################################################################################
        # Add default assay
        #####################################################################################
        self.create_assay(build_context=build_context, omics_type=omics_type_cv_term)

        #####################################################################################
        # Create Principal Investigator and project organization.
        # If PI is also submitter, link submitter as PI
        #####################################################################################
        self.create_principal_investigator(build_context=build_context)

        #####################################################################################
        # Define publication : No doi means pending status
        #####################################################################################
        self.create_publication(build_context=build_context)

        # #####################################################################################
        # # Create MS protocols for assay
        # #####################################################################################
        self.create_ms_protocol(build_context)

        # #####################################################################################
        # # Add raw and result data files
        # #####################################################################################
        self.create_data_files(build_context)

        #####################################################################################
        # Build and save dataset
        #####################################################################################

        mhd_dataset: BaseMhDatasetProfile = mhd_builder.build_dataset(
            start_item_refs=[mhd_study.id_]
        )
        filename = massive_study_id
        if isinstance(mhd_output_path, str):
            mhd_output_path = Path(mhd_output_path)
        mhd_output_path.mkdir(parents=True, exist_ok=True)
        output_filename = kwargs.get("mhd_output_filename") or f"{filename}.mhd.json"
        output_path = mhd_output_path / Path(output_filename)
        output_path.open("w").write(
            mhd_dataset.model_dump_json(
                indent=2, by_alias=True, exclude_none=True, serialize_as_any=True
            )
        )
        logger.info(
            "%s study MHD file is created with name: %s", massive_study_id, output_path
        )
        return mhd_dataset

    def create_publication(self, build_context: BuildContext):
        """Add publication records and publication status to the study.

        Publications with a title and a DOI from the PubMed lookup are added
        and linked to the study. If none can be resolved, the study is marked
        as pending publication when source publications exist, or as having no
        publication when the source has none.

        Args:
            build_context: Current study, metadata, and graph builder.
        """
        massive_study_id = build_context.massive_study_id
        mhd_study = build_context.mhd_study
        mhd_builder = build_context.mhd_builder
        summary = build_context.massive_data.get("summary")
        #####################################################################################
        # Publications
        #####################################################################################
        publications = summary.get("publications", []) or []
        if publications:
            pending_publication = None
            publication_list = set()
            for pub_title, pubmed_id in get_summary_publications(summary):
                input_folder = build_context.massive_input_folder_path
                if (
                    input_folder
                    and not (
                        Path(input_folder)
                        / f"{massive_study_id}_pubmed_{pubmed_id}.json"
                    ).exists()
                ):
                    logger.warning(
                        "PubMed summary %s_pubmed_%s.json not found in input "
                        "folder %s. Fetching it from the network.",
                        massive_study_id,
                        pubmed_id,
                        input_folder,
                    )
                doi, pubmed_json = fetch_pubmed_summary(
                    massive_study_id, pubmed_id, build_context.massive_input_folder_path
                )
                if doi:
                    publication_list.add(doi)
                    mhd_publication = mhd_domain.Publication(
                        uri=get_urn(massive_study_id, mhd_domain.Publication, doi),
                        title=pub_title,
                        pubmed_id=pubmed_id,
                        doi=doi,
                        author_list=[
                            x.get("name")
                            for x in pubmed_json.get("authors", []) or []
                            if len(x.get("name", "").strip()) > 4
                        ],
                    )
                    mhd_builder.add(mhd_publication)
                    mhd_builder.link(
                        mhd_publication,
                        "published-in",
                        mhd_study,
                        reverse_relationship_name="has-publication",
                    )
            if not publication_list:
                pending_publication = self.create_cv_term_object_from(
                    type_="descriptor",
                    cv=MISSING_PUBLICATION_REASON["pending publication"],
                )
                mhd_builder.add(pending_publication)
                mhd_builder.link(
                    mhd_study,
                    "defined-as",
                    pending_publication,
                    reverse_relationship_name="publication-status-of",
                )
        else:
            no_publication = self.create_cv_term_object_from(
                type_="descriptor", cv=MISSING_PUBLICATION_REASON["no publication"]
            )
            mhd_builder.add(no_publication)
            mhd_builder.link(
                mhd_study,
                "defined-as",
                no_publication,
                reverse_relationship_name="publication-status-of",
            )

    def get_dataset_class(self) -> type[T]:
        """Return the concrete dataset profile class from the generic type.

        Returns:
            The profile class supplied as this builder's type parameter.

        Raises:
            TypeError: If the builder was instantiated without a type parameter.
        """
        orig_class = getattr(self, "__orig_class__", None)
        if orig_class is not None:
            return get_args(orig_class)[0]
        raise TypeError("Could not instantiated with a type parameter")

    def create_dataset(
        self,
        massive_study_id: str,
        mhd_id: None | str,
        massive_data: dict[Literal["params", "summary"], Any],
        repository_name: str,
        target_mhd_model_profile_uri: None | str,
        target_mhd_model_schema_uri: None | str,
    ):
        """Create the dataset profile and populate repository metadata.

        Parses source revision and date values, chooses the profile and schema,
        and assigns identifiers and descriptive fields to a new profile.

        Args:
            massive_study_id: GNPS/MassIVE accession for the source study.
            mhd_id: Optional MHD accession; values not beginning with ``MHD``
                are ignored.
            massive_data: Loaded source parameters and study summary.
            repository_name: Display name of the source repository.
            target_mhd_model_profile_uri: Requested profile when not specified
                in source metadata.
            target_mhd_model_schema_uri: Requested schema when no profile
                default schema is available.

        Returns:
            A dataset instance of the builder's configured profile class.

        Raises:
            InvalidDatasetInput: If the source study accession is missing.
            UnsupportedDataset: If the profile in the source or configuration
                is not supported.
        """
        study_id = massive_study_id
        if not study_id or (massive_study_id and study_id != massive_study_id):
            raise InvalidDatasetInput(
                f"Study error is not defined or does not match input. Input: {study_id} {massive_study_id}"
            )

        submission_date, release_date = derive_massive_dates(
            massive_data.get("summary") or {}
        )
        # MassIVE summaries carry no revision information.
        repository_revision = None
        revision_date = release_date
        mhd_id = mhd_id if mhd_id and mhd_id.startswith("MHD") else None
        identifier = mhd_id or massive_study_id
        target_mhd_model_profile_uri = (
            massive_data.get("MHD_MODEL_PROFILE") or target_mhd_model_profile_uri
        )
        if target_mhd_model_profile_uri not in (
            MHD_MODEL_V1_0_LEGACY_PROFILE_NAME,
            MHD_MODEL_V0_1_LEGACY_PROFILE_NAME,
        ):
            raise UnsupportedDataset(
                f"Unsupported profile: {target_mhd_model_profile_uri}"
            )

        schema_uri = MHD_MODEL_PROFILE_SCHEMA_MAP.get(target_mhd_model_profile_uri)
        target_mhd_model_schema_uri = (
            schema_uri
            or target_mhd_model_schema_uri
            or MHD_MODEL_V1_0_DEFAULT_SCHEMA_NAME
        )
        now = datetime.datetime.now(datetime.UTC)
        title = massive_data.get("summary", {}).get("title") or ""
        dataset_class = self.get_dataset_class()
        dataset = dataset_class(
            uri=get_urn(identifier, dataset_class, None),
            repository_short_name="gnps",
            created_at=now,
            repository_name=repository_name,
            name=f"{identifier}: {title}",
            description=f"{repository_name} dataset with {study_id} accession",
            mhd_identifier=mhd_id,
            repository_identifier=study_id,
            schema_name=target_mhd_model_schema_uri,
            profile_uri=target_mhd_model_profile_uri,
            repository_revision=repository_revision or 0,
            repository_revision_datetime=revision_date,
            submission_date=submission_date,
            public_release_date=release_date,
        )
        return dataset

    def create_data_files(
        self, build_context: BuildContext
    ) -> dict[str, dict[str, list[mhd_domain.RawDataFile]]]:
        """Add raw data file nodes and links from the MassIVE file mapping.

        Entries without the expected separator and files in excluded paths are
        skipped. Recognized extensions get a format term; each retained file is
        linked to the study and assigned a URL assembled from MassIVE volume
        metadata and the file path.

        Args:
            build_context: Current study, source parameters, and graph builder.
        """
        #####################################################################################
        # raw-data files
        #####################################################################################
        params: dict = build_context.massive_data.get("params")
        mhd_builder = build_context.mhd_builder
        massive_study_id = build_context.massive_study_id
        mhd_study = build_context.mhd_study

        raw_data_files = params.get("upload_file_mapping", [])
        if isinstance(raw_data_files, str):
            raw_data_files = [raw_data_files]
        file_formats = {}
        file_format = None
        massive_volume = build_context.massive_volume
        study_public_ftp_url = None
        if massive_volume:
            study_public_ftp_url = (
                f"ftp://massive-ftp.ucsd.edu/{massive_volume}/{massive_study_id}"
            )

        for file in raw_data_files:
            if not file or "|" not in file:
                logger.warning("Skipping file %s, no | separator", file)
                continue
            _, raw_file_path = file.split("|", maxsplit=1)
            subpaths = raw_file_path.split("/")
            if len(subpaths) > 1:
                raw_file_path = "/".join(subpaths[1:])
            skip = False
            for ext in DATA_FILE_EXTENSIONS_TO_SKIP:
                if f"{ext}/" in raw_file_path.lower():
                    skip = True
                    break
            if skip:
                logger.debug("Skipping file %s", raw_file_path)
                continue
            extension = Path(raw_file_path).suffix
            extension_lower = extension.lower()
            if (extension_lower, False) in FILE_EXTENSIONS:
                data_format_cv = FILE_EXTENSIONS[(extension_lower, False)]

                if (extension_lower, False) not in file_formats:
                    file_format = self.create_cv_term_object(
                        type_="descriptor",
                        accession=data_format_cv.accession,
                        source=data_format_cv.source,
                        name=data_format_cv.name,
                    )
                    mhd_builder.add_node(file_format)
                    file_formats[(extension_lower, False)] = file_format
                file_format = file_formats[(extension_lower, False)]

            file_node = mhd_domain.RawDataFile(
                uri=get_urn(massive_study_id, mhd_domain.RawDataFile, raw_file_path),
                name=raw_file_path,
                metadata_file_refs=None,
                compression_format_ref=None,
                format_ref=file_format.id_ if file_format else None,
                extension=extension if extension else None,
                url_list=[],
            )

            # TODO: validate URL for all cases
            file_node.url_list.append(f"{study_public_ftp_url}/peak/{raw_file_path}")
            mhd_builder.add_node(file_node)
            mhd_builder.link(
                mhd_study,
                "has-raw-data-file",
                file_node,
                reverse_relationship_name="created-in",
            )

    def add_missing_characteristic_values(
        self,
        mhd_builder: MhDatasetBuilder,
        mhd_study: mhd_domain.Study,
        characteristic_name: str,
    ):
        """Add a characteristic definition with a ``not available`` value.

        Args:
            mhd_builder: Graph builder receiving the new nodes and links.
            mhd_study: Study that uses the characteristic definition.
            characteristic_name: Characteristic label and managed term key.
        """
        characteristic_type = self.create_cv_term_object_from(
            "characteristic-type",
            cv=COMMON_CHARACTERISTIC_DEFINITIONS[characteristic_name],
        )
        mhd_builder.add(characteristic_type)
        characteristic_definition = mhd_domain.CharacteristicDefinition(
            uri=get_urn(
                mhd_study.repository_identifier,
                mhd_domain.CharacteristicDefinition,
                characteristic_name,
            ),
            name=characteristic_name,
            characteristic_type_ref=characteristic_type.id_,
        )
        mhd_builder.add(characteristic_definition)
        mhd_builder.link(
            characteristic_definition,
            "has-type",
            characteristic_type,
            reverse_relationship_name="type-of",
        )
        mhd_builder.link(
            mhd_study,
            "has-characteristic-definition",
            characteristic_definition,
            reverse_relationship_name="used-in",
        )
        characteristic_value = self.create_cv_term_object_from(
            "characteristic-value", cv=COMMON_MISSING_DATA_TERMS["not available"]
        )
        mhd_builder.add(characteristic_value)
        mhd_builder.link(
            characteristic_definition,
            "has-instance",
            characteristic_value,
            reverse_relationship_name="instance-of",
        )

    def create_ms_protocol(self, build_context: BuildContext):
        """Add the default mass spectrometry protocol and instrument values.

        Creates and links the protocol type, protocol, index tag, instrument
        parameter definition, and one parameter value per listed instrument.

        Args:
            build_context: Current study, source parameters, and vocabulary
                lookup helpers.
        """
        params = build_context.massive_data.get("params")
        mhd_builder = build_context.mhd_builder
        massive_study_id = build_context.massive_study_id
        mhd_study = build_context.mhd_study
        protocol_type_node = None

        protocol_name = "mass spectrometry"
        if protocol_name in COMMON_PROTOCOLS:
            type_ = "protocol-type"
        else:
            type_ = "x-msv-protocol-type"
        protocol_type_node = self.create_cv_term_object_from(
            type_=type_, cv=definitions.COMMON_PROTOCOLS_MAP[protocol_name]
        )
        mhd_builder.add(protocol_type_node, use_label_for_invalid_cv_term=True)
        ms_protocol = mhd_domain.Protocol(
            uri=get_urn(
                mhd_study.repository_identifier,
                mhd_domain.Protocol,
                protocol_name,
            ),
            name=protocol_name,
            repository_identifier=protocol_name,
            protocol_type_ref=protocol_type_node.id_,
            description=None,
        )
        mhd_builder.add(ms_protocol, use_label_for_invalid_cv_term=True)

        mhd_builder.link(
            ms_protocol,
            "has-type",
            protocol_type_node,
            reverse_relationship_name="type-of",
        )
        protocol_idx = 0
        index_number_node = self.create_cv_term_object(
            type_="descriptor",
            source="NCIT",
            accession="NCIT:C25390",
            name="Index",
        )
        if index_number_node.id_ not in mhd_builder.objects:
            mhd_builder.add(index_number_node)
        tag_list = [KeyValue(key=index_number_node.id_, value=protocol_idx)]

        mhd_builder.link(
            mhd_study,
            "has-protocol",
            ms_protocol,
            reverse_relationship_name="used-in",
            tag_list=tag_list,
        )

        ms_instrument_cv = COMMON_PARAMETER_DEFINITIONS["mass spectrometry instrument"]
        ms_instrument_parameter_type = self.create_cv_term_object_from(
            type_="parameter-type", cv=ms_instrument_cv
        )
        ms_instrument_definition = mhd_domain.ParameterDefinition(
            uri=get_urn(massive_study_id, mhd_domain.ParameterDefinition, "Instrument"),
            name="Instrument",
            parameter_type_ref=ms_instrument_parameter_type.id_,
        )
        mhd_builder.add(
            ms_instrument_parameter_type, use_label_for_invalid_cv_term=True
        )
        mhd_builder.add(ms_instrument_definition, use_label_for_invalid_cv_term=True)
        mhd_builder.link(
            ms_instrument_definition,
            "has-type",
            ms_instrument_parameter_type,
            reverse_relationship_name="type-of",
        )
        mhd_builder.link(
            ms_protocol,
            "has-parameter-definition",
            ms_instrument_definition,
            reverse_relationship_name="used-in",
        )
        ms_instrument: str = params.get(
            "dataset.instrument", ""
        )  # set value if not valid
        ms_instrument_list = [x.strip() for x in ms_instrument.split(";") if x]
        for item in ms_instrument_list:
            cv_term = None
            if ":" in item:
                source = item.split(":")[0].lower()
                cv_term, _ = build_context.cv_term_helper.find_cv_term_with_accession(
                    source=source, accession=item
                )
            else:
                cv_term = self.convert_to_cv_term_with_mapping(
                    group="mass spectrometry instrument",
                    val=item,
                    cv_term_suggestion=build_context.cv_term_suggestion,
                )
            if cv_term:
                val = self.create_cv_term_object_from(
                    type_="parameter-value", cv=cv_term
                )
            else:
                val = self.create_cv_term_object(
                    type_="parameter-value", name=item, source="", accession=""
                )
            mhd_builder.add(val)
            mhd_builder.link(
                ms_instrument_definition,
                "has-instance",
                val,
                reverse_relationship_name="instance-of",
            )

    def create_principal_investigator(
        self, build_context: BuildContext
    ) -> tuple[mhd_domain.Person, mhd_domain.Organization]:
        """Add principal investigators and their reported organizations.

        People without both a name and a valid email are skipped. Each accepted
        person is linked to the study as submitter and principal investigator;
        reported institutions are added and linked as affiliations.

        Args:
            build_context: Current study, source summary, and graph builder.
        """
        mhd_study = build_context.mhd_study
        mhd_builder = build_context.mhd_builder
        massive_study_id = build_context.massive_study_id
        summary = build_context.massive_data.get("summary")
        #####################################################################################
        # contact as submitter and principal investigator
        #####################################################################################
        pis = summary.get("pis", []) or {}

        if not pis:
            return

        organizations = dict[str, mhd_domain.Organization]()
        for pi in pis:
            submitter_full_name = pi.get("name", None) or ""
            submitter_email = self.parse_email(massive_study_id, pi.get("email"))
            if not submitter_full_name or not submitter_email:
                continue
            mhd_contact = mhd_domain.Person(
                uri=get_urn(
                    massive_study_id,
                    mhd_domain.Person,
                    submitter_email or submitter_full_name,
                ),
                full_name=submitter_full_name,
                email_list=submitter_email,
            )
            mhd_builder.add(mhd_contact)
            # An assumption is made that PI is also submitter
            mhd_builder.link(
                mhd_contact,
                "submits",
                mhd_study,
                reverse_relationship_name="submitted-by",
            )

            mhd_builder.link(
                mhd_contact,
                "principal-investigator-of",
                mhd_study,
                reverse_relationship_name="has-principal-investigator",
            )
            organization_name = pi.get("institution", "") or ""
            if organization_name and len(organization_name) > 1:
                if organization_name not in organizations:
                    organizations[organization_name] = mhd_domain.Organization(
                        uri=get_urn(
                            massive_study_id,
                            mhd_domain.Organization,
                            organization_name,
                        ),
                        name=organization_name,
                    )
                    mhd_builder.add(organizations[organization_name])
                mhd_builder.link(
                    organizations[organization_name],
                    "affiliated-with",
                    mhd_contact,
                    reverse_relationship_name="has-affiliation",
                )

    def parse_email(self, massive_study_id, email: str) -> list[str]:
        """Split, validate, and normalize an email address list.

        Semicolons and commas are accepted as separators. Invalid addresses are
        logged and omitted.

        Args:
            massive_study_id: Accession included in validation log messages.
            email: Delimited email address string.

        Returns:
            Valid email addresses in lowercase, or an empty list.
        """
        if not email or len(email) < 5:
            logger.warning("%s: '%s' email is not valid.", massive_study_id, email)
            return []
        email = email.replace(";", ",")
        email = email.replace(" ", "")
        emails = []
        for x in email.split(","):
            try:
                validate_email(x.strip())
                emails.append(x.strip().lower())
            except Exception as ex:
                logger.warning(
                    "%s: '%s' email is not valid. %s", massive_study_id, email, ex
                )

        return emails

    def create_submitter(
        self, build_context: BuildContext
    ) -> tuple[mhd_domain.Person, mhd_domain.Organization]:
        """Create a submitter and organization from a first-analysis record.

        The method reads contact and institution fields from
        ``build_context.first_analysis['STUDY']``, adds the person and
        organization, and links them to each other and the study.

        Args:
            build_context: Context exposing the first analysis, study, and
                graph builder.

        Returns:
            The created submitter and organization.

        Note:
            The context must expose ``first_analysis``; that field is not part
            of :class:`BuildContext`.
        """
        first_analysis = build_context.first_analysis
        study_section: dict[str, Any] = first_analysis.get("STUDY", {})
        submitter_first_name = study_section.get("FIRST_NAME", "")
        submitter_last_name = study_section.get("LAST_NAME", "")
        submitter_phone = study_section.get("PHONE", "")
        submitter_address = study_section.get("ADDRESS", "")
        submitter_full_name = " ".join(
            [x for x in (submitter_first_name, submitter_last_name) if x]
        ).strip()
        mhd_study_organization = None
        if submitter_full_name:
            submitter_email = study_section.get("EMAIL", None)
            submitter_emails = self.parse_email(
                build_context.mhd_study.repository_identifier, submitter_email
            )
            identifier = (
                submitter_emails[0].lower()
                if submitter_emails
                else submitter_full_name.lower()
            )
            mhd_submitter = mhd_domain.Person(
                uri=get_urn(
                    build_context.mhd_study.repository_identifier,
                    mhd_domain.Person,
                    identifier,
                ),
                full_name=submitter_full_name,
                email_list=submitter_emails or None,
                address_list=[submitter_address] if submitter_address else None,
                phone_list=[submitter_phone] if submitter_phone else None,
            )
            build_context.mhd_builder.add(mhd_submitter)
            build_context.mhd_builder.link(
                mhd_submitter,
                "submits",
                build_context.mhd_study,
                reverse_relationship_name="submitted-by",
            )
            organization_name = study_section.get("INSTITUTE", "")
            organization__ror_id = study_section.get("INSTITUTE_ROR_ID", "")
            ror_id = organization__ror_id or ""
            if ror_id:
                term = build_context.cv_term_suggestion.match_cv_term(
                    CvTerm(name=ror_id, source="ror"), cv_list=["ror"]
                )
                if term:
                    organization_name = term.name
                ror_id = term.accession if term else None
                # if ror_id and not ror_id.startswith(("http://", "https://")):
                #     ror_id = cv_term_helper.get_uri(term)

            organization_address = study_section.get("ADDRESS", "")
            mhd_study_organization = mhd_domain.Organization(
                uri=get_urn(
                    build_context.mhd_study.repository_identifier,
                    mhd_domain.Organization,
                    organization_name.lower(),
                ),
                name=organization_name,
                address=organization_address,
                ror_id=ror_id or None,
            )
            build_context.mhd_builder.add(mhd_study_organization)
            build_context.mhd_builder.link(
                mhd_submitter,
                "affiliated-with",
                mhd_study_organization,
                reverse_relationship_name="affiliates",
            )

        return mhd_submitter, mhd_study_organization

    def create_assay(self, build_context: BuildContext, omics_type: CvTerm):
        """Add the default mass spectrometry assay and source metadata file.

        Creates the assay, its assay and technology terms, the supplied omics
        term, and a link from the study. Also adds the source ``params.xml``
        metadata file and links it to the study.

        Args:
            build_context: Current study and graph builder.
            omics_type: Ontology term describing the study's omics type.

        Returns:
            The newly created assay node.
        """
        massive_tab_file_format = self.create_cv_term_object(
            type_="descriptor",
            accession="EDAM:format_2332",
            source="EDAM",
            name="XML",
        )

        build_context.mhd_builder.add(massive_tab_file_format)
        study_id = build_context.massive_study_id
        file_name = "params.xml"
        massive_download_url = "https://massive.ucsd.edu/ProteoSAFe/DownloadResultFile"
        metadata_http_file_url = (
            f"{massive_download_url}?file=f.{study_id}%2Fccms_parameters%2Fparams.xml"
        )

        extension = ".xml"
        metadata_file = mhd_domain.MetadataFile(
            uri=get_urn(study_id, mhd_domain.MetadataFile, file_name),
            name=file_name,
            url_list=[metadata_http_file_url],
            extension=extension,
            format_ref=massive_tab_file_format.id_,
        )

        build_context.mhd_builder.add(metadata_file)
        build_context.mhd_builder.link(
            build_context.mhd_study,
            "has-metadata-file",
            metadata_file,
            reverse_relationship_name="describes",
        )
        assay_type = COMMON_ASSAY_TYPES.get("ms")
        technology_type = COMMON_TECHNOLOGY_TYPES.get("mass spectrometry assay")

        measurement_type = COMMON_MEASUREMENT_TYPES.get("untargeted")
        omics_type_node = self.create_cv_term_object_from(
            type_="descriptor", cv=omics_type
        )
        technology_type_node = self.create_cv_term_object_from(
            type_="descriptor", cv=technology_type
        )
        assay_type_node = self.create_cv_term_object_from(
            type_="descriptor", cv=assay_type
        )
        measurement_type_node = self.create_cv_term_object_from(
            type_="descriptor", cv=measurement_type
        )
        if omics_type_node:
            build_context.mhd_builder.add(omics_type_node)
        if technology_type_node:
            build_context.mhd_builder.add(technology_type_node)
        if assay_type_node:
            build_context.mhd_builder.add(assay_type_node)
        if measurement_type_node:
            build_context.mhd_builder.add(measurement_type_node)
        assay_name = "assay-01"
        assay = mhd_domain.Assay(
            uri=get_urn(
                build_context.mhd_study.repository_identifier,
                mhd_domain.Assay,
                "assay-01",
            ),
            name=assay_name,
            metadata_file_ref=None,
            technology_type_ref=technology_type_node.id_
            if technology_type_node
            else None,
            assay_type_ref=assay_type_node.id_ if assay_type_node else None,
            measurement_type_ref=measurement_type_node.id_
            if measurement_type_node
            else None,
            omics_type_ref=omics_type_node.id_ if omics_type_node else None,
            protocol_refs=[],
        )
        build_context.mhd_builder.add(assay)
        build_context.mhd_builder.link(
            build_context.mhd_study,
            "has-assay",
            assay,
            reverse_relationship_name="part-of",
        )

        return assay

    def create_keywords(self, build_context: BuildContext) -> None:
        """Add submitter keywords and infer the study's omics type.

        Reads ``dataset.keywords``, extracts a ``dataset_type`` value when
        present, and adds the remaining first comma-separated keyword group as
        keyword nodes.

        Args:
            build_context: Current study, source parameters, and graph builder.

        Returns:
            The matched omics term, defaulting to metabolomics when unrecognized.
        """
        #####################################################################################
        # Submitter keywords
        #####################################################################################
        params = build_context.massive_data.get("params")
        mhd_builder = build_context.mhd_builder
        mhd_study = build_context.mhd_study

        keywords = [
            x.strip()
            for x in params.get("dataset.keywords", "").split(";")
            if x and x.strip()
        ]

        omics_type_list = [
            (x, x.split(":")[1].lower())
            for x in keywords
            if ":" in x and to_snake(x.split(":")[0]) == "dataset_type"
        ]

        key, omics_type = omics_type_list[0] if omics_type_list else ("", "")
        if key:
            keywords.remove(key)
            keywords.append(omics_type)

        omics_type_cv_term = COMMON_OMICS_TYPES.get(
            omics_type.lower(), COMMON_OMICS_TYPES.get("metabolomics")
        )
        if keywords:
            keyword_items = [
                x.strip() for x in keywords[0].split(",") if x and x.strip()
            ]
            for item in keyword_items:
                keyword = self.create_cv_term_object(
                    type_="descriptor",
                    source="",
                    accession="",
                    name=item,
                )
                mhd_builder.add_node(keyword)
                mhd_builder.link(
                    mhd_study,
                    "has-submitter-keyword",
                    keyword,
                    reverse_relationship_name="keyword-of",
                )
        return omics_type_cv_term

    def create_subject_characteristics(self, build_context: BuildContext) -> None:
        """Add organism, organism part, disease, and cell type characteristics.

        Missing values are represented by ``not available``. Species values
        with vocabulary accessions are resolved and added as organism instances.

        Args:
            build_context: Current study, source parameters, and graph builder.
        """

        ########################################################################
        # Add missing characteristics
        ########################################################################
        for missing_characteristic in ["organism part", "disease", "cell type"]:
            self.add_missing_characteristic_values(
                mhd_builder=build_context.mhd_builder,
                mhd_study=build_context.mhd_study,
                characteristic_name=missing_characteristic,
            )

        params = build_context.massive_data["params"]
        massive_study_id = build_context.massive_study_id
        mhd_builder = build_context.mhd_builder
        mhd_study = build_context.mhd_study
        species: str = params.get("dataset.species", "")  # set value if not valid
        species_list = [
            x.strip() for x in species.split(";") if x and x.strip() and ":" in x
        ]
        if species_list:
            organism = COMMON_CHARACTERISTIC_DEFINITIONS["organism"]
            organism_characteristic_type = self.create_cv_term_object_from(
                type_="characteristic-type", cv=organism
            )
            organism_characteristic_definition = mhd_domain.CharacteristicDefinition(
                uri=get_urn(
                    massive_study_id, mhd_domain.CharacteristicDefinition, "species"
                ),
                repository_identifier=massive_study_id + ":species",
                characteristic_type_ref=organism_characteristic_type.id_,
                name="species",
            )
            mhd_builder.add(organism_characteristic_type)
            mhd_builder.add(organism_characteristic_definition)
            mhd_builder.link(
                organism_characteristic_definition,
                "has-type",
                organism_characteristic_type,
                reverse_relationship_name="type-of",
            )
            mhd_builder.link(
                mhd_study,
                "has-characteristic-definition",
                organism_characteristic_definition,
                reverse_relationship_name="used-in",
            )
            for item in species_list:
                cv_term, _ = build_context.cv_term_helper.find_cv_term_with_accession(
                    source=item.split(":")[0].lower(), accession=item
                )
                if cv_term:
                    cv_term_object = self.create_cv_term_object_from(
                        "characteristic-value", cv=cv_term
                    )
                    mhd_builder.add(cv_term_object, use_label_for_invalid_cv_term=True)

                    mhd_builder.link(
                        organism_characteristic_definition,
                        "has-instance",
                        cv_term_object,
                        reverse_relationship_name="instance-of",
                    )
        else:
            self.add_missing_characteristic_values(
                mhd_builder=build_context.mhd_builder,
                mhd_study=build_context.mhd_study,
                characteristic_name="organism",
            )

    def create_cv_term_object(
        self, type_: str, accession: str, source: str, name: str | list
    ) -> mhd_domain.CvTermObject:
        """Create a CV term object, retaining identifiers only as a pair.

        Args:
            type_: MHD term-object type.
            accession: Vocabulary accession, if available.
            source: Vocabulary source, if available.
            name: Term label or labels.

        Returns:
            A term object with source and accession when both are supplied;
            otherwise a name-only term object.
        """
        if not source or not accession:
            if source or accession:
                logger.warning(
                    "Source or accession is not defined for term %s: '%s', '%s'",
                    name,
                    source,
                    accession,
                )
            return mhd_domain.CvTermObject(type_=type_, name=name)

        return mhd_domain.CvTermObject(
            type_=type_, accession=accession, source=source, name=name
        )

    def create_cv_term_object_from(
        self, type_: str, cv: CvTerm
    ) -> mhd_domain.CvTermObject:
        """Create an MHD term object from a vocabulary term.

        Args:
            type_: MHD term-object type.
            cv: Vocabulary term to copy.

        Returns:
            A term object, or ``None`` when the term or its name is missing.
        """
        if not cv or not cv.name:
            return None
        if not cv.source or not cv.accession:
            return mhd_domain.CvTermObject(type_=type_, name=cv.name)

        return mhd_domain.CvTermObject(
            type_=type_, accession=cv.accession, source=cv.source, name=cv.name
        )

    def create_cv_term_value_object(
        self,
        type_: str,
        accession: str = "",
        source: str = "",
        name: str | list = "",
        value: None | str | list = None,
        unit: None | UnitCvTerm = None,
    ) -> mhd_domain.CvTermValueObject:
        """Create a CV term value object with optional value and unit.

        List-valued names and values are joined with commas. Vocabulary source
        and accession are retained only when both are present; a unit is
        included for name-only terms.

        Args:
            type_: MHD term-value type.
            accession: Vocabulary accession, if available.
            source: Vocabulary source, if available.
            name: Term label or labels.
            value: Associated value or values.
            unit: Optional unit term.

        Returns:
            The constructed term value object.
        """
        # value may contain multipal values for same field
        # contacanate them
        if name and isinstance(name, list):
            name = ", ".join(name)
        if value and isinstance(value, list):
            value = ", ".join(value)
        unit_cv = None
        if unit and (not source or not accession):
            unit_cv = UnitCvTerm(name=unit.name) if unit else None

        if not source or not accession:
            return mhd_domain.CvTermValueObject(
                type_=type_, name=name, value=value, unit=unit_cv
            )

        return mhd_domain.CvTermValueObject(
            type_=type_,
            accession=accession,
            source=source,
            name=name,
            value=value,
            unit=unit_cv,
        )

    def create_study(
        self,
        mhd_builder: MhDatasetBuilder,
        massive_data: dict[Literal["params", "summary"], Any],
        massive_study_id: str,
        dataset_provider: mhd_domain.CvTermValueObject,
        config: Gnps2MhdConfiguration,
        mhd_id: None | str = None,
    ) -> mhd_domain.Study:
        """Create a study node, set initial properties, and link its provider.

        Title and description use the summary first and source parameters as
        fallbacks. HTML is removed from the description. Repository URLs and
        submission/release dates are derived from the study summary.

        Args:
            mhd_builder: Graph builder receiving the study and provider link.
            massive_data: Loaded source parameters and study summary.
            massive_study_id: GNPS/MassIVE accession, for example ``MSV000001``.
            dataset_provider: Data-provider node to associate with the study.
            config: Configuration providing default license values.
            mhd_id: Optional MHD identifier.

        Returns:
            The created MHD study node.
        """

        summary = massive_data.get("summary", {})
        params = massive_data.get("params", {})
        massive_volume = params.get("massive_volume", "")

        #####################################################################################
        # Study title and description
        #####################################################################################
        study_title = summary.get("title", "") or params.get("desc", "")
        study_description = summary.get("description", "") or params.get(
            "dataset.comments", ""
        )
        #####################################################################################
        # Set license from default values
        #####################################################################################
        license_name = config.default_dataset_license
        license = config.default_dataset_license_url

        if not study_description or study_description == "-":
            study_description = study_title

        #####################################################################################
        # Submission and public release date values
        #####################################################################################

        submission_date, release_date = derive_massive_dates(summary)

        #####################################################################################

        task = summary.get("task", "")
        massive_study_repository_urls = [
            f"https://massive.ucsd.edu/ProteoSAFe/dataset.jsp?task={task}",
            f"https://gnps.ucsd.edu/ProteoSAFe/result.jsp?task={task}&view=advanced_view",
        ]
        if massive_volume:
            massive_study_repository_urls.append(
                f"ftp://massive-ftp.ucsd.edu/{massive_volume}/{massive_study_id}/"
            )
        #####################################################################################

        mhd_study = mhd_domain.Study(
            uri=get_urn(massive_study_id, mhd_domain.Study, "000"),
            repository_identifier=massive_study_id,
            created_by_ref=dataset_provider.id_,
            mhd_identifier=mhd_id,
            title=study_title,
            description=BeautifulSoup(study_description, "html.parser").get_text(),
            license=license,
            license_name=license_name,
            submission_date=submission_date,
            public_release_date=release_date,
            url_list=massive_study_repository_urls,
            protocol_refs=[],
        )
        mhd_builder.add(mhd_study)
        mhd_builder.add_node(dataset_provider, use_label_for_invalid_cv_term=True)
        mhd_builder.link(
            dataset_provider,
            "provides",
            mhd_study,
            reverse_relationship_name="provided-by",
        )

        return mhd_study

    def create_data_provider(
        self, repository_name: str
    ) -> mhd_domain.CvTermValueObject:
        """Create a data-provider term with the repository name as its value.

        Args:
            repository_name: Display name of the source repository.

        Returns:
            The created data-provider node.
        """
        dataset_provider = self.create_cv_term_value_object(
            type_="data-provider",
            source="NCIT",
            accession="NCIT:C189151",
            name="Study Data Repository",
            value=repository_name,
        )

        return dataset_provider

    def add_characteristic_value(
        self,
        mhd_builder: MhDatasetBuilder,
        mhd_study,
        characteristic_type,
        characteristic_definition,
        characteristic_value,
        only_add_node: bool = False,
    ):
        """Add a characteristic value and, optionally, its definition.

        Unless ``only_add_node`` is true, the characteristic type and
        definition are added and linked to the study. The value is always added
        and linked as an instance of the definition.

        Args:
            mhd_builder: Graph builder receiving nodes and relationships.
            mhd_study: Study that uses the characteristic definition.
            characteristic_type: Type term for the characteristic.
            characteristic_definition: Definition to link to the study.
            characteristic_value: Value to add as an instance.
            only_add_node: Skip adding and linking the type and definition.
        """
        if not only_add_node:
            mhd_builder.add(characteristic_type, use_label_for_invalid_cv_term=True)
            mhd_builder.add(
                characteristic_definition, use_label_for_invalid_cv_term=True
            )
            mhd_builder.link(
                characteristic_definition,
                "has-type",
                characteristic_type,
                reverse_relationship_name="type-of",
            )
            mhd_builder.link(
                mhd_study,
                "has-characteristic-definition",
                characteristic_definition,
                reverse_relationship_name="used-in",
            )
        mhd_builder.add(characteristic_value, use_label_for_invalid_cv_term=True)

        mhd_builder.link(
            characteristic_definition,
            "has-instance",
            characteristic_value,
            reverse_relationship_name="instance-of",
        )

    def define_protocol_parameters(
        self,
        build_context: BuildContext,
        protocol: mhd_domain.Protocol,
        protocol_section: dict[str, Any],
        excludes: list[str],
    ) -> mhd_domain.SampleRunConfiguration:
        """Create parameter definitions and values for a protocol section.

        Fields listed in ``excludes`` and empty values are skipped. Known
        parameter names use managed terms; other names receive MassIVE-specific
        parameter types. The generated definitions and values are linked to the
        protocol and a sample run configuration.

        Args:
            build_context: Current study, graph builder, and term suggestions.
            protocol: Protocol whose parameter definitions are being created.
            protocol_section: Source field names and parameter values.
            excludes: Field names to omit from the configuration.

        Returns:
            The populated configuration, or ``None`` when no parameter values
            were created.
        """
        # (massive_term_mappings, _, _) = get_cv_terms_mapping()
        # sample_run_configurations = {}

        repository_id = protocol.repository_identifier

        configuration = mhd_domain.SampleRunConfiguration(
            uri=get_urn(
                build_context.mhd_study.repository_identifier,
                mhd_domain.SampleRunConfiguration,
                repository_id,
            ),
            protocol_ref=protocol.id_,
        )
        configuration.parameter_value_refs = []
        build_context.mhd_builder.add(configuration)
        # sample_run_configurations[protocol.repository_identifier] = configuration
        protocol_name = (
            protocol.name if ":" not in protocol.name else protocol.name.split(":")[1]
        )
        massive_parameter_map = definitions.MW_PROTOCOL_PARAMETER_DEFINITIONS_MAP[
            protocol_name
        ]
        common_parameters_map = definitions.COMMON_PROTOCOL_PARAMETER_DEFINITIONS_MAP[
            protocol_name
        ]
        for field in protocol_section:
            if field and protocol_section.get(field) and field not in excludes:
                field_val = protocol_section.get(field)
                if not field_val or field_val == "-":
                    continue
                # define parameter name from field name.
                # Replace _ to space and make lowercase it
                definition_name = field.replace("_", " ").lower()
                # create common data types.
                # If they are not defined in MHD model, create custom type with prefix x-msv-
                if definition_name in common_parameters_map:
                    parameter_type = self.create_cv_term_object_from(
                        type_="parameter-type",
                        cv=common_parameters_map[definition_name],
                    )
                elif definition_name in massive_parameter_map:
                    parameter_type = self.create_cv_term_object_from(
                        type_="x-msv-parameter-type",
                        cv=massive_parameter_map[definition_name],
                    )
                else:
                    # TODO: this is an example CV term for storage
                    parameter_type = self.create_cv_term_object(
                        type_="x-msv-parameter-type",
                        source="",
                        accession="",
                        name=definition_name,
                    )
                build_context.mhd_builder.add(
                    parameter_type, use_label_for_invalid_cv_term=True
                )
                def_id = f"{protocol.repository_identifier}:{definition_name}".lower()
                definition = mhd_domain.ParameterDefinition(
                    uri=get_urn(
                        build_context.mhd_study.repository_identifier,
                        mhd_domain.ParameterDefinition,
                        def_id,
                    ),
                    repository_identifier=def_id,
                    name=definition_name,
                    parameter_type_ref=parameter_type.id_,
                )
                build_context.mhd_builder.add(
                    definition, use_label_for_invalid_cv_term=True
                )
                protocol.parameter_definition_refs.append(definition.id_)

                # Define parameter value type.
                # If it is type of a definition that has custom type, create custom value with prefix x-msv-
                type_ = (
                    "x-msv-parameter-value"
                    if parameter_type.type_.startswith("x-msv-")
                    else "parameter-value"
                )

                # if isinstance(field_val, dict):
                #     cv_term = definitions.convert_to_cv_term(
                #         protocol_section.get(field, {})
                #     )
                #     term = massive_term_mappings.get(parameter_type.name.lower(), {}).get(
                #         cv_term.name.lower()
                #     )
                #     cv_term = term[0] if term else cv_term
                # else:
                #     term = massive_term_mappings.get(parameter_type.name.lower(), {}).get(
                #         field_val.lower()
                #     )
                #     cv_term = term if term else CvTerm(name=field_val)
                cv_term = self.convert_to_cv_term_with_mapping(
                    parameter_type.name.lower(),
                    field_val,
                    cv_term_suggestion=build_context.cv_term_suggestion,
                )
                field_value = self.create_cv_term_value_object(
                    type_=type_,
                    accession=cv_term.accession if cv_term else "",
                    source=cv_term.source if cv_term else "",
                    name=cv_term.name if cv_term else "",
                )
                configuration.parameter_value_refs.append(field_value.id_)
                build_context.mhd_builder.add(
                    field_value, use_label_for_invalid_cv_term=True
                )
                build_context.mhd_builder.link(
                    definition,
                    "has-type",
                    parameter_type,
                    reverse_relationship_name="type-of",
                )
                build_context.mhd_builder.link(
                    protocol,
                    "has-parameter-definition",
                    definition,
                    reverse_relationship_name="used-in",
                )
                build_context.mhd_builder.link(
                    definition,
                    "has-instance",
                    field_value,
                    reverse_relationship_name="instance-of",
                )
        return configuration if configuration.parameter_value_refs else None

    def convert_str_to_datetime(self, date_str: str) -> datetime.datetime:
        """Parse a date string into a datetime value.

        Args:
            date_str: Human-readable date string accepted by ``dateutil``.

        Returns:
            The parsed datetime, or ``None`` for an empty input.
        """
        if not date_str:
            return None
        return dateutil.parser.parse(date_str)
