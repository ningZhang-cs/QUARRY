import pickle
from pathlib import Path

from src.config import CONFIG
from src.dataset.dataset import Dataset


def _load_dataset(path: Path) -> Dataset:
    with open(path, "rb") as f:
        return pickle.load(f)


TRANSBENCH_DEV_SAMPLED_FILE = (
    Path(CONFIG.ROOT_DIR) / "data/TRANSBENCH_DEV_SAMPLED_DATASET.pkl"
)
TRANSBENCH_DEV_DATASET: Dataset = _load_dataset(TRANSBENCH_DEV_SAMPLED_FILE)

TRANSBENCH_TEST_SAMPLED_FILE = (
    Path(CONFIG.ROOT_DIR) / "data/TRANSBENCH_TEST_SAMPLED_DATASET.pkl"
)
TRANSBENCH_TEST_DATASET: Dataset = _load_dataset(TRANSBENCH_TEST_SAMPLED_FILE)
