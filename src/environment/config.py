from dataclasses import dataclass
import typing as t
from serde import serde

DoneCondition = t.Literal["initial-goal-only", "initial-goal-or-decomposition"]
LemmaContext = t.Literal[
    "preceding-lines",
    "preceding-lemmas-only",
    "preceding-lemmas-and-selected-premises",
    "perfect-premises",
    "none",
]


@serde
@dataclass
class EnvironmentConfig:
    done_condition: DoneCondition = "initial-goal-only"
    lemma_context: LemmaContext = "preceding-lemmas-and-selected-premises"


    definition_dependency_depth: int = 4

    def __post_init__(self):
        self.validate()

    def validate(self):

        assert self.definition_dependency_depth >= 1
