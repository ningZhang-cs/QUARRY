import typing as t
from pathlib import Path

from src.config import CONFIG
from src.utils import get_logger

DatasetName = t.Literal[
    "dev",
    "test",
    "wigderson_dev",
    "wigderson_test",
    "coq_bb5_dev",
    "coq_bb5_test",
    "pnvrocqlib_dev",
    "pnvrocqlib_test",
    "transbench_dev",
    "transbench_test",
]
DATASET_NAMES: t.List[DatasetName] = [
    "dev",
    "test",
    "wigderson_dev",
    "wigderson_test",
    "coq_bb5_dev",
    "coq_bb5_test",
    "pnvrocqlib_dev",
    "pnvrocqlib_test",
    "transbench_dev",
    "transbench_test",
]

LemmaContext = t.Literal[
    "preceding-lines",
    "preceding-lemmas-only",
    "preceding-lemmas-and-selected-premises",
    "perfect-premises",
]
LEMMA_CONTEXTS: t.List[LemmaContext] = [
    "preceding-lines",
    "preceding-lemmas-only",
    "preceding-lemmas-and-selected-premises",
    "perfect-premises",
]

RESULTS_DIR = (
    (Path(CONFIG.ROOT_DIR) / "data/evaluation/recursive_decompose").resolve().absolute()
)
LOGGER = get_logger("evaluation.recursive_decompose")
