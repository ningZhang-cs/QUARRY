import typing as t
from uuid import uuid4
from pathlib import Path
import json
import click

from .utils import DATASET_NAMES, LEMMA_CONTEXTS, DatasetName
from .recursive_decompose_eval import RecursiveDecomposeEval, offline_eval_from_trace, offline_replay_from_trace
from .tuning import (
    DEFAULT_TUNE_FEATURES,
    TuneBudget,
    TuneSearch,
    tune_difficulty_model_on_dev,
    resolve_difficulty_model_path,
)
from src.utils import set_run_uuid
from src.llm.model_names import OpenaiChatModelName, OPENAI_CHAT_MODEL_NAMES
from src.evaluation.time_budget_utils import (
    TimeBudgetParseError,
    max_time_budget_minutes,
    parse_time_budget_values,
)


@click.group()
def cli():
    pass


def _resolve_difficulty_mode(
    difficulty_mode: t.Optional[str],
    *,
    lemma_context: str,
    enable_hammer: bool,
    max_depth: int,
    model: str,
    rollout: int,
    enable_refinement: bool,
    num_processes: int,
    tune_features: t.Optional[str] = None,
    tune_budget: t.Optional[TuneBudget] = None,
    tune_search: t.Optional[TuneSearch] = None,
    tune_out_dir: t.Optional[str] = None,
    echo_best_weights: bool = False,
) -> t.Optional[str]:
    if not difficulty_mode:
        return None

    resolved = resolve_difficulty_model_path(difficulty_mode)
    if resolved is not None:
        return resolved

    if difficulty_mode in DATASET_NAMES:
        feat_list = [x.strip() for x in str(tune_features or "").split(",") if x.strip()]
        budget = tune_budget or TuneBudget()
        search = tune_search or TuneSearch()
        tune_res = tune_difficulty_model_on_dev(
            dev_dataset=t.cast(DatasetName, difficulty_mode),
            lemma_context=lemma_context,
            enable_hammer=enable_hammer,
            max_depth=max_depth,
            model=model,
            rollout=rollout,
            enable_refinement=enable_refinement,
            num_processes=num_processes,
            features=feat_list if feat_list else None,
            budget=budget,
            search=search,
            out_dir=tune_out_dir,
        )
        click.echo(f"[tuning] tuned difficulty model written to: {tune_res.tuned_model_path}")
        if echo_best_weights:
            click.echo(f"[tuning] best weights: {tune_res.best_weights}")
        return tune_res.tuned_model_path

    raise click.BadParameter(
        "--difficulty-mode must be a JSON path OR a dev dataset name (e.g. wigderson_dev)"
    )


@cli.command(help="run recursive decompose on the dataset")
@click.option(
    "-d",
    "--dataset",
    type=click.Choice(DATASET_NAMES),
    required=True,
    help="the dataset to run recursive decompose on",
)
@click.option(
    "-l",
    "--lemma",
    type=str,
    required=False,
    multiple=True,
    help="a specific lemma in the dataset. If specified, only run for this lemma",
)
@click.option(
    "-t",
    "--enable-hammer",
    is_flag=True,
    help="enable hammer for simple lemmas",
)
@click.option(
    "--hammer-timeout",
    type=int,
    default=30,
    show_default=True,
    help="CoqHammer ATP timeout per goal in seconds",
)
@click.option(
    "-c",
    "--context",
    type=click.Choice(LEMMA_CONTEXTS),
    default="preceding-lemmas-only",
    help="the context to use when decomposing",
)
@click.option(
    "-m",
    "--max-depth",
    type=int,
    default=12,
    help="the maximum recursion depth",
)
@click.option(
    "-o",
    "--model",
    type=click.Choice(OPENAI_CHAT_MODEL_NAMES),
    default="deepseek-v3-2-251201",
    help="the model to use for decomposition",
)
@click.option(
    "-r",
    "--rollout",
    type=int,
    default=3,
    help="number of rollouts per decomposition attempt",
)
@click.option(
    "--max-requests-per-example",
    type=int,
    default=None,
    show_default=True,
    help="max LLM request budget per example (counted by n)",
)
@click.option(
    "--max-minutes-per-example",
    type=str,
    multiple=True,
    default=(),
    show_default=True,
    help="per-theorem wall-clock budget in minutes; supports repeated values or comma-separated lists like 10,20,30",
)
@click.option(
    "--use-direct-proof/--no-direct-proof",
    "use_direct_proof_prompt",
    default=True,
    show_default=True,
    help="enable an additional direct-proof prompt (ablation switch)",
)
@click.option(
    "--only-direct-proof",
    is_flag=True,
    default=False,
    show_default=True,
    help="ablation baseline: only attempt direct proof, skip decomposition/recursion",
)
@click.option(
    "-n",
    "--num-processes",
    type=int,
    default=1,
    help="the number of processes to use",
)
@click.option(
    "-u",
    "--uuid",
    type=str,
    required=False,
    help="the uuid of the run to resume. leave empty to start a new run",
)
@click.option(
    "--disable-refinement",
    is_flag=True,
    help="disable proof refinement",
)
@click.option(
    "--disable-difficulty-ranking",
    is_flag=True,
    help="disable difficulty-based decomposition candidate ranking (keep LLM filtering)",
)
@click.option(
    "--disable-llm-ranking",
    is_flag=True,
    help="disable LLM filtering for decomposition candidates",
)
@click.option(
    "--trace-candidates",
    is_flag=True,
    help="enable candidate pool tracing (nodes.jsonl, candidates.jsonl)",
)
@click.option(
    "--trace-dir",
    type=str,
    default=None,
    help="trace output directory (per-example subdir will be created)",
)
@click.option(
    "--trace-run-id",
    type=str,
    default=None,
    help="trace run id (optional override; default uuid)",
)
@click.option(
    "--trace-write-intros-state",
    is_flag=True,
    help="include intros-state for valid sublemmas in trace",
)
@click.option(
    "--ranking-strategy",
    type=click.Choice(["weighted", "random"]),
    default="weighted",
    show_default=True,
    help="candidate ranking strategy",
)
@click.option(
    "--ranking-aggregation",
    type=click.Choice(["max", "mean", "sum"]),
    default="max",
    show_default=True,
    help="aggregation for weighted ranking",
)
@click.option(
    "--ranking-random-seed",
    type=int,
    default=0,
    show_default=True,
    help="random seed for random ranking",
)
@click.option(
    "--online-top-b",
    type=int,
    default=1,
    show_default=True,
    help="max candidates tried per node during online run",
)
@click.option(
    "--online-try-all-topb",
    is_flag=True,
    help="try all topB candidates even if earlier ones succeed",
)

@click.option(
    "--difficulty-mode",
    "difficulty_mode",
    type=str,
    required=False,
    default=None,
    help="difficulty strategy: JSON path (use directly) OR a dev dataset name (auto-tune on dev then run)",
)
@click.option(
    "--difficulty-model",
    "difficulty_mode",
    type=str,
    required=False,
    default=None,
    help="(deprecated) alias of --difficulty-mode",
)

@click.option(
    "--tune-num-candidates",
    type=int,
    default=10,
    show_default=True,
    help="number of candidate weight vectors in stage1",
)
@click.option(
    "--tune-subset-size",
    type=int,
    default=5,
    show_default=True,
    help="number of dev problems used in stage1 (cheap screening)",
)
@click.option(
    "--tune-top-k",
    type=int,
    default=3,
    show_default=True,
    help="keep top-k candidates after stage1",
)
@click.option(
    "--tune-sigma",
    type=float,
    default=0.6,
    show_default=True,
    help="log-normal noise sigma for sampling weights around 1.0",
)
@click.option(
    "--tune-seed",
    type=int,
    default=0,
    show_default=True,
    help="random seed for candidate sampling and subset selection",
)
@click.option(
    "--tune-features",
    type=str,
    default=",".join(DEFAULT_TUNE_FEATURES),
    show_default=True,
    help="comma-separated feature names used for tuning",
)
@click.option(
    "--tune-out-dir",
    type=str,
    default=None,
    help="optional directory to write candidate/tuned models",
)
def run(
    dataset,
    lemma,
    enable_hammer,
    hammer_timeout,
    context,
    max_depth,
    model,
    rollout,
    max_requests_per_example,
    max_minutes_per_example,
    use_direct_proof_prompt,
    only_direct_proof,
    num_processes,
    uuid,
    disable_refinement,
    disable_difficulty_ranking,
    disable_llm_ranking,
    trace_candidates,
    trace_dir,
    trace_run_id,
    trace_write_intros_state,
    ranking_strategy,
    ranking_aggregation,
    ranking_random_seed,
    online_top_b,
    online_try_all_topb,
    difficulty_mode,
    tune_num_candidates,
    tune_subset_size,
    tune_top_k,
    tune_sigma,
    tune_seed,
    tune_features,
    tune_out_dir,
):

    try:
        time_budget_checkpoints_minutes = parse_time_budget_values(max_minutes_per_example)
    except TimeBudgetParseError as e:
        raise click.BadParameter(str(e), param_hint="--max-minutes-per-example")

    max_minutes_budget = max_time_budget_minutes(time_budget_checkpoints_minutes)

    if uuid is None:
        uuid = uuid4().hex


    if only_direct_proof:
        use_direct_proof_prompt = True

    set_run_uuid(uuid)

    difficulty_model_path = _resolve_difficulty_mode(
        difficulty_mode,
        lemma_context=context,
        enable_hammer=enable_hammer,
        max_depth=max_depth,
        model=model,
        rollout=rollout,
        enable_refinement=not disable_refinement,
        num_processes=num_processes,
        tune_features=tune_features,
        tune_budget=TuneBudget(subset_size=int(tune_subset_size), top_k=int(tune_top_k)),
        tune_search=TuneSearch(
            num_candidates=int(tune_num_candidates),
            sigma=float(tune_sigma),
            seed=int(tune_seed),
        ),
        tune_out_dir=tune_out_dir,
        echo_best_weights=True,
    )

    eval_runner = RecursiveDecomposeEval(
        uuid=uuid,
        dataset_name=dataset,
        lemma_context=context,
        enable_hammer=enable_hammer,
        hammer_timeout=hammer_timeout,
        max_recursion_depth=max_depth,
        lemmas=list(lemma),
        model=model,
        rollout=rollout,
        max_requests_per_example=max_requests_per_example,
        max_minutes_per_example=max_minutes_budget,
        time_budget_checkpoints_minutes=time_budget_checkpoints_minutes,
        use_direct_proof_prompt=use_direct_proof_prompt,
        only_direct_proof=only_direct_proof,
        enable_refinement=not disable_refinement,
        enable_decomposition_difficulty_ranking=not disable_difficulty_ranking,
        enable_llm_decomposition_ranking=not disable_llm_ranking,
        difficulty_model_path=difficulty_model_path,
        ranking_strategy=ranking_strategy,
        ranking_aggregation=ranking_aggregation,
        ranking_random_seed=ranking_random_seed,
        online_top_b=online_top_b,
        online_try_all_topb=online_try_all_topb,
        trace_enabled=trace_candidates,
        trace_dir=trace_dir,
        trace_run_id=trace_run_id,
        trace_write_intros_state=trace_write_intros_state,
    )

    eval_runner.run(num_processes)


@cli.command(help="log information about a run")
@click.option(
    "-d",
    "--dataset",
    type=click.Choice(DATASET_NAMES),
    required=True,
    help="the dataset",
)
@click.option(
    "-c",
    "--context",
    type=click.Choice(LEMMA_CONTEXTS),
    default="preceding-lemmas-only",
    help="the context used",
)
@click.option(
    "-m",
    "--max-depth",
    type=int,
    default=12,
    help="the maximum recursion depth",
)
@click.option(
    "-t",
    "--enable-hammer",
    is_flag=True,
    help="whether hammer was enabled",
)
@click.option(
    "-u",
    "--uuid",
    type=str,
    required=False,
    help="the uuid of the run",
)
@click.option(
    "-l",
    "--lemma",
    type=str,
    required=False,
    multiple=True,
    help="specific lemmas",
)
@click.option(
    "-o",
    "--model",
    type=click.Choice(OPENAI_CHAT_MODEL_NAMES),
    default="deepseek-v3-2-251201",
    help="the model used",
)
@click.option(
    "-r",
    "--rollout",
    type=int,
    default=3,
    help="number of rollouts",
)
@click.option(
    "--max-minutes-per-example",
    type=str,
    multiple=True,
    default=(),
    show_default=True,
    help="per-theorem wall-clock budget in minutes; supports repeated values or comma-separated lists like 10,20,30",
)
@click.option(
    "--use-direct-proof/--no-direct-proof",
    "use_direct_proof_prompt",
    default=False,
    show_default=True,
    help="match directory naming when direct-proof prompt was enabled",
)
@click.option(
    "--disable-refinement",
    is_flag=True,
    help="whether refinement was disabled",
)
@click.option(
    "--disable-difficulty-ranking",
    is_flag=True,
    help="disable difficulty-based decomposition candidate ranking (keep LLM filtering)",
)
@click.option(
    "--ranking-strategy",
    type=click.Choice(["weighted", "random"]),
    default="weighted",
    show_default=True,
    help="candidate ranking strategy",
)
@click.option(
    "--ranking-aggregation",
    type=click.Choice(["max", "mean", "sum"]),
    default="max",
    show_default=True,
    help="aggregation for weighted ranking",
)
@click.option(
    "--ranking-random-seed",
    type=int,
    default=0,
    show_default=True,
    help="random seed for random ranking",
)

@click.option(
    "--difficulty-mode",
    "difficulty_mode",
    type=str,
    required=False,
    default=None,
    help="difficulty strategy: JSON path OR a dev dataset name (auto-tune on dev)",
)
@click.option(
    "--difficulty-model",
    "difficulty_mode",
    type=str,
    required=False,
    default=None,
    help="(deprecated) alias of --difficulty-mode",
)
def info(dataset, context, max_depth, enable_hammer, uuid, lemma, model, rollout, max_minutes_per_example, use_direct_proof_prompt, disable_refinement, disable_difficulty_ranking, ranking_strategy, ranking_aggregation, ranking_random_seed, difficulty_mode):

    try:
        time_budget_checkpoints_minutes = parse_time_budget_values(max_minutes_per_example)
    except TimeBudgetParseError as e:
        raise click.BadParameter(str(e), param_hint="--max-minutes-per-example")

    max_minutes_budget = max_time_budget_minutes(time_budget_checkpoints_minutes)

    if uuid is not None:
        set_run_uuid(uuid)

    difficulty_model_path = _resolve_difficulty_mode(
        difficulty_mode,
        lemma_context=context,
        enable_hammer=enable_hammer,
        max_depth=max_depth,
        model=model,
        rollout=rollout,
        enable_refinement=not disable_refinement,
        num_processes=1,
    )

    eval_runner = RecursiveDecomposeEval(
        uuid=uuid,
        dataset_name=dataset,
        lemma_context=context,
        enable_hammer=enable_hammer,
        max_recursion_depth=max_depth,
        lemmas=list(lemma),
        model=model,
        rollout=rollout,
        max_minutes_per_example=max_minutes_budget,
        time_budget_checkpoints_minutes=time_budget_checkpoints_minutes,
        use_direct_proof_prompt=use_direct_proof_prompt,
        enable_refinement=not disable_refinement,
        enable_decomposition_difficulty_ranking=not disable_difficulty_ranking,
        difficulty_model_path=difficulty_model_path,
        ranking_strategy=ranking_strategy,
        ranking_aggregation=ranking_aggregation,
        ranking_random_seed=ranking_random_seed,
    )
    eval_runner.log_info()


@cli.command(help="evaluate and output results")
@click.option(
    "-d",
    "--dataset",
    type=click.Choice(DATASET_NAMES),
    required=True,
    help="the dataset",
)
@click.option(
    "-c",
    "--context",
    type=click.Choice(LEMMA_CONTEXTS),
    default="preceding-lemmas-only",
    help="the context used",
)
@click.option(
    "-m",
    "--max-depth",
    type=int,
    default=12,
    help="the maximum recursion depth",
)
@click.option(
    "-t",
    "--enable-hammer",
    is_flag=True,
    help="whether hammer was enabled",
)
@click.option(
    "-u",
    "--uuid",
    type=str,
    required=True,
    help="the uuid of the run",
)
@click.option(
    "-o",
    "--model",
    type=click.Choice(OPENAI_CHAT_MODEL_NAMES),
    default="deepseek-v3-2-251201",
    help="the model used",
)
@click.option(
    "-r",
    "--rollout",
    type=int,
    default=3,
    help="number of rollouts",
)
@click.option(
    "--use-direct-proof/--no-direct-proof",
    "use_direct_proof_prompt",
    default=False,
    show_default=True,
    help="match directory naming when direct-proof prompt was enabled",
)
@click.option(
    "--disable-refinement",
    is_flag=True,
    help="whether refinement was disabled",
)
@click.option(
    "--disable-difficulty-ranking",
    is_flag=True,
    help="disable difficulty-based decomposition candidate ranking (keep LLM filtering)",
)
@click.option(
    "--ranking-strategy",
    type=click.Choice(["weighted", "random"]),
    default="weighted",
    show_default=True,
    help="candidate ranking strategy",
)
@click.option(
    "--ranking-aggregation",
    type=click.Choice(["max", "mean", "sum"]),
    default="max",
    show_default=True,
    help="aggregation for weighted ranking",
)
@click.option(
    "--ranking-random-seed",
    type=int,
    default=0,
    show_default=True,
    help="random seed for random ranking",
)

@click.option(
    "--difficulty-mode",
    "difficulty_mode",
    type=str,
    required=False,
    default=None,
    help="difficulty strategy: JSON path OR a dev dataset name (auto-tune on dev)",
)
@click.option(
    "--difficulty-model",
    "difficulty_mode",
    type=str,
    required=False,
    default=None,
    help="(deprecated) alias of --difficulty-mode",
)
def evaluate(dataset, context, max_depth, enable_hammer, uuid, model, rollout, use_direct_proof_prompt, disable_refinement, disable_difficulty_ranking, ranking_strategy, ranking_aggregation, ranking_random_seed, difficulty_mode):

    set_run_uuid(uuid)

    difficulty_model_path = _resolve_difficulty_mode(
        difficulty_mode,
        lemma_context=context,
        enable_hammer=enable_hammer,
        max_depth=max_depth,
        model=model,
        rollout=rollout,
        enable_refinement=not disable_refinement,
        num_processes=1,
    )

    eval_runner = RecursiveDecomposeEval(
        uuid=uuid,
        dataset_name=dataset,
        lemma_context=context,
        enable_hammer=enable_hammer,
        max_recursion_depth=max_depth,
        lemmas=[],
        model=model,
        rollout=rollout,
        max_requests_per_example=None,
        use_direct_proof_prompt=use_direct_proof_prompt,
        enable_refinement=not disable_refinement,
        enable_decomposition_difficulty_ranking=not disable_difficulty_ranking,
        difficulty_model_path=difficulty_model_path,
        ranking_strategy=ranking_strategy,
        ranking_aggregation=ranking_aggregation,
        ranking_random_seed=ranking_random_seed,
    )
    eval_runner.output_evaluation()


@cli.command(help="offline evaluation on traced candidates")
@click.option(
    "--trace-dir",
    type=str,
    required=True,
    help="trace directory containing candidates.jsonl",
)
@click.option(
    "--ranking-strategy",
    type=click.Choice(["weighted", "random"]),
    default="weighted",
    show_default=True,
)
@click.option(
    "--ranking-aggregation",
    type=click.Choice(["max", "mean", "sum"]),
    default="max",
    show_default=True,
)
@click.option(
    "--ranking-random-seed",
    type=int,
    default=0,
    show_default=True,
)
@click.option(
    "--budget-b",
    type=int,
    default=1,
    show_default=True,
    help="max candidates tried per node",
)
@click.option(
    "--random-over",
    type=click.Choice(["valid", "all"]),
    default="valid",
    show_default=True,
    help="random baseline over valid-only or all candidates",
)
@click.option(
    "--output",
    type=str,
    default=None,
    help="output path for offline evaluation json",
)
@click.option(
    "--difficulty-mode",
    "difficulty_mode",
    type=str,
    default=None,
    help="difficulty model JSON path for offline re-scoring",
)
@click.option(
    "--difficulty-features",
    type=str,
    default=None,
    help="comma-separated feature names to keep (others dropped)",
)
@click.option(
    "--recompute-scores",
    is_flag=True,
    help="recompute difficulty scores from trace intros-state",
)
def offline_eval(
    trace_dir,
    ranking_strategy,
    ranking_aggregation,
    ranking_random_seed,
    budget_b,
    random_over,
    output,
    difficulty_mode,
    difficulty_features,
    recompute_scores,
):
    feat_list = [x.strip() for x in str(difficulty_features or "").split(",") if x.strip()]
    res = offline_eval_from_trace(
        trace_dir=trace_dir,
        ranking_strategy=ranking_strategy,
        ranking_aggregation=ranking_aggregation,
        ranking_random_seed=ranking_random_seed,
        budget_b=budget_b,
        random_over=random_over,
        difficulty_mode=difficulty_mode,
        difficulty_features=feat_list if feat_list else None,
        recompute_scores=recompute_scores,
        output_path=output,
    )
    click.echo(json.dumps(res, indent=2, ensure_ascii=False))


@cli.command(help="offline end-to-end replay on traced candidates")
@click.option(
    "--trace-dir",
    type=str,
    required=True,
    help="trace directory containing candidates.jsonl (or a parent dir with per-example traces)",
)
@click.option(
    "--ranking-strategy",
    type=click.Choice(["weighted", "random"]),
    default="weighted",
    show_default=True,
)
@click.option(
    "--ranking-aggregation",
    type=click.Choice(["max", "mean", "sum"]),
    default="max",
    show_default=True,
)
@click.option(
    "--ranking-random-seed",
    type=int,
    default=0,
    show_default=True,
)
@click.option(
    "--budget-b",
    type=int,
    default=1,
    show_default=True,
    help="max candidates tried per node",
)
@click.option(
    "--random-over",
    type=click.Choice(["valid", "all"]),
    default="valid",
    show_default=True,
    help="random baseline over valid-only or all candidates",
)
@click.option(
    "--max-depth",
    type=int,
    default=None,
    help="optional max depth cutoff during replay",
)
@click.option(
    "--assume-missing-as-solved",
    is_flag=True,
    help="treat missing child nodes as solved",
)
@click.option(
    "--output",
    type=str,
    default=None,
    help="output path for offline replay json",
)
@click.option(
    "--difficulty-mode",
    "difficulty_mode",
    type=str,
    default=None,
    help="difficulty model JSON path for offline re-scoring",
)
@click.option(
    "--difficulty-features",
    type=str,
    default=None,
    help="comma-separated feature names to keep (others dropped)",
)
@click.option(
    "--recompute-scores",
    is_flag=True,
    help="recompute difficulty scores from trace intros-state",
)
def offline_replay(
    trace_dir,
    ranking_strategy,
    ranking_aggregation,
    ranking_random_seed,
    budget_b,
    random_over,
    max_depth,
    assume_missing_as_solved,
    output,
    difficulty_mode,
    difficulty_features,
    recompute_scores,
):
    feat_list = [x.strip() for x in str(difficulty_features or "").split(",") if x.strip()]
    res = offline_replay_from_trace(
        trace_dir=trace_dir,
        ranking_strategy=ranking_strategy,
        ranking_aggregation=ranking_aggregation,
        ranking_random_seed=ranking_random_seed,
        budget_b=budget_b,
        random_over=random_over,
        max_depth=max_depth,
        assume_missing_as_solved=assume_missing_as_solved,
        difficulty_mode=difficulty_mode,
        difficulty_features=feat_list if feat_list else None,
        recompute_scores=recompute_scores,
        output_path=output,
    )
    click.echo(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    cli()
