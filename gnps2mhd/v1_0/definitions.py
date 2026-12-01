from mhd_model.domain_utils import get_urn as default_get_urn
from mhd_model.model.v1_0.rules.managed_cv_terms import (
    COMMON_ASSAY_TYPES,
    COMMON_CHARACTERISTIC_DEFINITIONS,
    COMMON_MEASUREMENT_TYPES,
    COMMON_OMICS_TYPES,
    COMMON_PROTOCOLS,
    COMMON_STUDY_FACTOR_DEFINITIONS,
)
from mhd_model.shared.model import CvTerm, IdentifiableMhdModel


class UnsupportedDataset(Exception): ...


class InvalidDatasetInput(Exception): ...


## GNPS RELATED CONFIGURATION ###
##############################################################################################################

REPOSITORY_NAME = "GNPS / MassIVE"
PUBLIC_MASSIVE_STUDY_URL_PREFIX = (
    "https://massive.ucsd.edu/ProteoSAFe/dataset.jsp?task="
)
GNPS_ASSAY_TYPES = {
    "LC-MS": COMMON_ASSAY_TYPES["lc-ms"],
    "GC-MS": COMMON_ASSAY_TYPES["gc-ms"],
    # TODO: Add more assay types if needed
}
GNPS_MEASUREMENT_TYPES = {
    "targeted": COMMON_MEASUREMENT_TYPES["targeted"],
    "untargeted": COMMON_MEASUREMENT_TYPES["untargeted"],
}

DEFAULT_OMICS_TYPE = COMMON_OMICS_TYPES["metabolomics"]

COMMON_PROTOCOLS_MAP = COMMON_PROTOCOLS

GNPS_PROTOCOLS_MAP = COMMON_PROTOCOLS_MAP.copy()

COMMON_CHARACTERISTICS_MAP = COMMON_CHARACTERISTIC_DEFINITIONS

GNPS_CHARACTERISTICS_MAP = COMMON_CHARACTERISTICS_MAP.copy()

MANAGED_STUDY_FACTOR_MAP = COMMON_STUDY_FACTOR_DEFINITIONS

DATA_FILE_EXTENSIONS_TO_SKIP = [".raw", ".d"]

# TODO: Update based on current dataset file extensions
FILE_EXTENSIONS: dict[tuple[str, bool], CvTerm] = {
    (".d", True): CvTerm(
        source="MS", accession="MS:1002302", name="Bruker Container format"
    ),
    (".raw", False): CvTerm(
        source="EDAM", accession="EDAM:format_3712", name="Thermo RAW"
    ),
    (".raw", True): CvTerm(
        source="EDAM", accession="EDAM:format_3858", name="Waters RAW"
    ),
    (".wiff", False): CvTerm(
        source="EDAM", accession="EDAM:format_3710", name="WIFF format"
    ),
    (".mzml", False): CvTerm(source="EDAM", accession="EDAM:format_3244", name="mzML"),
    (".mzdata", False): CvTerm(
        source="EDAM", accession="EDAM:format_3834", name="mzData"
    ),
    (".mzxml", False): CvTerm(
        source="EDAM", accession="EDAM:format_3654", name="mzXML"
    ),
    (".ibd", False): CvTerm(source="EDAM", accession="EDAM:format_3839", name="ibd"),
}


def get_urn(
    dataset_id: str,
    node_class: type[IdentifiableMhdModel],
    identifier: None | str,
    urn_namespace: str = "mhd",
    repository_short_name: None | str = "msv",
) -> str:
    return default_get_urn(
        urn_namespace=urn_namespace,
        dataset_id=dataset_id,
        repository_short_name=repository_short_name,
        node_class=node_class,
        identifier=identifier,
    )
