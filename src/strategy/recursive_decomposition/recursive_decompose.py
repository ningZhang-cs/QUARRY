import typing as t

from src.dataset import Example
from src.environment import Environment
from src.llm import Usage
from src.strategy.types_renamed import MakeAgentAndEnvironment, Strategy
from src.utils import get_logger

from .models import RecursiveDecomposeConfig
from .runner import RecursiveDecomposeRunner

LOGGER = get_logger("strategy.recursive_decompose")


def recursive_decompose(
    example: Example,
    make_agent_and_environment: MakeAgentAndEnvironment,
    config: t.Optional[RecursiveDecomposeConfig] = None,
    usage: t.Optional[Usage] = None,
) -> t.Tuple[t.Optional[Environment], Usage, t.Dict[str, t.Any]]:

    config = config or RecursiveDecomposeConfig()
    usage = usage or Usage(name=f"recursive_decompose_{example.name}")

    LOGGER.info(f"Starting recursive decompose: {example.name}")
    print(f"\n{'='*80}")
    print(f"🎯 Recursive Decompose: {example.name}")
    print(f"{'='*80}\n")


    runner = RecursiveDecomposeRunner(
        example=example,
        make_agent_and_environment=make_agent_and_environment,
        config=config,
        usage=usage,
    )


    success, final_environment = runner.run()


    refinement_stats = runner.get_refinement_stats()


    if final_environment is not None:
        if success:
            LOGGER.info("✅ Recursive decompose succeeded!")
        else:
            LOGGER.info("❌ Recursive decompose failed")
        return final_environment, usage, refinement_stats

    LOGGER.info("❌ Recursive decompose failed")
    return None, usage, refinement_stats


__TYPE_CHECK: Strategy[RecursiveDecomposeConfig] = recursive_decompose
