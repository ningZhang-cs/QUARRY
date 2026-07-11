#!/usr/bin/env python3
import importlib.util
from pathlib import Path

MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "src/strategy/recursive_decomposition/weight_learning/mvp_learn_weights.py"
)
SPEC = importlib.util.spec_from_file_location("mvp_learn_weights", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

if __name__ == "__main__":
    MODULE.main()
