import typing as t
from pathlib import Path
import json
import random
import re
import traceback
import signal
import sys
import tqdm
from tqdm_multiprocess import TqdmMultiProcessPool
from tqdm_multiprocess.logger import setup_logger_tqdm
from pythonjsonlogger import jsonlogger

from .utils import LOGGER, RESULTS_DIR, DatasetName
from .run_recursive_decompose_for_example import (
    ProcessArg,
    ProcessFn,
    run_recursive_decompose_for_example_tuple,
)
from src.dataset import (
    Result,
    Example,
    Dataset,
    COQGYM_DEV_SAMPLED_DATASET,
    COQGYM_TEST_SAMPLED_DATASET,
    COQ_WIGDERSON_DEV_SAMPLED_DATASET,
    COQ_WIGDERSON_TEST_SAMPLED_DATASET,
    COQ_BB5_DEV_DATASET,
    COQ_BB5_TEST_DATASET,
    PNV_ROCQLIB_DEV_DATASET,
    PNV_ROCQLIB_TEST_DATASET,
    TRANSBENCH_DEV_DATASET,
    TRANSBENCH_TEST_DATASET,
)
from src.llm.model_names import OpenaiChatModelName
from src.environment import LemmaContext
from src.llm import Usage
from src.coq_runtime import get_coq_runtime_profile
from src.strategy.recursive_decomposition.weight_learning.mvp_learn_weights import (
    _features_from_hyps_goal as wlearn_features_from_hyps_goal,
    _features_from_statement as wlearn_features_from_statement,
    FEATURE_NAMES as WLEARN_FEATURE_NAMES,
    FEATURE_VERSION as WLEARN_FEATURE_VERSION,
    score_sublemma_features,
)
from src.evaluation.time_budget_utils import (
    load_time_budget_report,
    max_time_budget_minutes,
    resolve_time_budget_checkpoints,
    time_budget_suffix,
    write_time_budget_report,
)


class RecursiveDecomposeEval:


    uuid: str
    dataset_name: DatasetName
    lemma_context: LemmaContext
    enable_hammer: bool
    hammer_timeout: int
    max_recursion_depth: int
    model: OpenaiChatModelName
    rollout: int
    max_requests_per_example: t.Optional[int]
    max_minutes_per_example: t.Optional[float]
    time_budget_checkpoints_minutes: t.List[float]
    use_direct_proof_prompt: bool
    only_direct_proof: bool
    enable_refinement: bool
    enable_decomposition_difficulty_ranking: bool

    dataset: Dataset
    lemmas: t.List[str]

    result: Result

    proofs: t.Dict[Example, t.Optional[str]]

    def __init__(
        self,
        uuid: str,
        dataset_name: DatasetName,
        lemma_context: LemmaContext,
        enable_hammer: bool,
        max_recursion_depth: int,
        lemmas: t.List[str] = [],
        model: OpenaiChatModelName = "deepseek-v3-2-251201",
        rollout: int = 3,
        max_requests_per_example: t.Optional[int] = None,
        max_minutes_per_example: t.Optional[float] = None,
        time_budget_checkpoints_minutes: t.Optional[t.Iterable[float]] = None,
        use_direct_proof_prompt: bool = True,
        only_direct_proof: bool = False,
        enable_refinement: bool = True,
        enable_decomposition_difficulty_ranking: bool = True,
        enable_llm_decomposition_ranking: bool = True,
        difficulty_model_path: t.Optional[str] = None,
        ranking_strategy: str = "weighted",
        ranking_aggregation: str = "max",
        ranking_random_seed: int = 0,
        online_top_b: int = 1,
        online_try_all_topb: bool = False,
        trace_enabled: bool = False,
        trace_dir: t.Optional[str] = None,
        trace_run_id: t.Optional[str] = None,
        trace_write_intros_state: bool = False,
        hammer_timeout: int = 30,
    ):
        self.uuid = uuid
        self.dataset_name = dataset_name
        self.lemma_context = lemma_context
        self.enable_hammer = enable_hammer
        self.hammer_timeout = max(1, int(hammer_timeout))
        self.max_recursion_depth = max_recursion_depth
        self.model = model
        self.rollout = rollout
        self.max_requests_per_example = max_requests_per_example
        self.time_budget_checkpoints_minutes = resolve_time_budget_checkpoints(
            max_minutes_per_example,
            time_budget_checkpoints_minutes,
        )
        self.max_minutes_per_example = max_time_budget_minutes(
            self.time_budget_checkpoints_minutes
        )
        self.use_direct_proof_prompt = bool(use_direct_proof_prompt)
        self.only_direct_proof = bool(only_direct_proof)
        self.enable_refinement = enable_refinement
        self.enable_decomposition_difficulty_ranking = enable_decomposition_difficulty_ranking
        self.enable_llm_decomposition_ranking = enable_llm_decomposition_ranking
        self.difficulty_model_path = difficulty_model_path
        self.ranking_strategy = ranking_strategy
        self.ranking_aggregation = ranking_aggregation
        self.ranking_random_seed = ranking_random_seed
        self.online_top_b = online_top_b
        self.online_try_all_topb = online_try_all_topb
        self.trace_enabled = trace_enabled
        self.trace_dir = trace_dir
        self.trace_run_id = trace_run_id
        self.trace_write_intros_state = trace_write_intros_state


        if dataset_name == "dev":
            self.dataset = COQGYM_DEV_SAMPLED_DATASET
        elif dataset_name == "test":
            self.dataset = COQGYM_TEST_SAMPLED_DATASET
        elif dataset_name == "wigderson_dev":
            self.dataset = COQ_WIGDERSON_DEV_SAMPLED_DATASET
        elif dataset_name == "wigderson_test":
            self.dataset = COQ_WIGDERSON_TEST_SAMPLED_DATASET
        elif dataset_name == "coq_bb5_dev":
            self.dataset = COQ_BB5_DEV_DATASET
        elif dataset_name == "coq_bb5_test":
            self.dataset = COQ_BB5_TEST_DATASET
        elif dataset_name == "pnvrocqlib_dev":
            self.dataset = PNV_ROCQLIB_DEV_DATASET
        elif dataset_name == "pnvrocqlib_test":
            self.dataset = PNV_ROCQLIB_TEST_DATASET
        elif dataset_name == "transbench_dev":
            self.dataset = TRANSBENCH_DEV_DATASET
        elif dataset_name == "transbench_test":
            self.dataset = TRANSBENCH_TEST_DATASET
        else:
            raise ValueError(f"Unknown dataset: {dataset_name}")

        self.lemmas = lemmas
        self.__load_from_files()

    @property
    def name(self):

        hammer_str = "with_hammer" if self.enable_hammer else "no_hammer"
        refinement_str = "with_ref" if self.enable_refinement else "no_ref"


        diff_rank_suffix = "" if self.enable_decomposition_difficulty_ranking else "_no_diff_rank"

        only_dp_suffix = "_only_direct_proof" if self.only_direct_proof else ""
        timeout_suffix = time_budget_suffix(self.time_budget_checkpoints_minutes)
        return (
            f"{self.dataset_name}_{hammer_str}_depth_{self.max_recursion_depth}_rollout_{self.rollout}_"
            f"{refinement_str}_{self.lemma_context}{diff_rank_suffix}{only_dp_suffix}{timeout_suffix}"
        )

    @property
    def directory_path(self):
        return self.result.directory_path

    @property
    def filtered_dataset(self):


        if len(self.lemmas) == 0:
            return self.dataset

        lemma_set = set(self.lemmas)
        return [
            example
            for example in self.dataset
            if (example.location.lemma_name in lemma_set) or (example.name in lemma_set)
        ]

    @property
    def filtered_example_names(self) -> t.List[str]:
        return [example.name for example in self.filtered_dataset]

    def _write_time_budget_report(self):
        if not self.time_budget_checkpoints_minutes:
            return None
        return write_time_budget_report(
            directory_path=self.directory_path,
            example_names=self.filtered_example_names,
            checkpoints_minutes=self.time_budget_checkpoints_minutes,
            per_example_outcomes=self.example_time_outcomes,
        )

    def _print_time_budget_summary(self):
        if not self.time_budget_checkpoints_minutes:
            return
        summary = self._write_time_budget_report()
        if summary is None:
            return
        print("\n⏱️  Time-budget checkpoints:")
        for row in summary["per_budget"]:
            print(
                f"  <= {row['label']}: {row['successes']}/{row['total_examples']} ({row['success_rate'] * 100:.1f}%)"
            )

    def run(self, num_processes: int):

        self.__setup_logging()


        pool_ref = []

        def signal_handler(signum, frame):

            print("\n⚠️  Interrupt signal received. Cleaning up...")
            if pool_ref:
                try:
                    pool_ref[0].close()
                    pool_ref[0].terminate()
                    pool_ref[0].join()
                    print("✅ Pool cleaned up")
                except Exception as e:
                    print(f"❌ Error during cleanup: {e}")
            sys.exit(1)


        old_handler = signal.signal(signal.SIGINT, signal_handler)

        LOGGER.info(
            f"running recursive decompose for {len(self.filtered_dataset)} examples",
            extra={
                "num_examples": len(self.filtered_dataset),
                "max_recursion_depth": self.max_recursion_depth,
                "rollout": self.rollout,
                "enable_hammer": self.enable_hammer,
                "enable_refinement": self.enable_refinement,
                "max_minutes_per_example": self.max_minutes_per_example,
                "uuid": self.uuid,
            },
        )

        tasks: t.List[t.Tuple[ProcessFn, ProcessArg]] = self.__get_multiprocessing_tasks()


        if self.lemmas and len(self.filtered_dataset) == 0:
            print(
                "⚠️  No matching lemmas found for -l/--lemma filter. "
                "Note: -l expects a lemma name (example.location.lemma_name) or the full example.name."
            )

        pool: t.Optional[TqdmMultiProcessPool] = None

        try:
            if len(tasks) > 0:
                pool = TqdmMultiProcessPool(num_processes)
                pool_ref.append(pool)

            with tqdm.tqdm(total=len(tasks), dynamic_ncols=True) as global_progress:
                global_progress.set_description("Overall progress")
                if pool is not None:
                    _results: t.List[t.Tuple[Example, t.Optional[str], Usage, bool, t.Dict[str, t.Any]]] = pool.map(
                        global_progress, tasks, self.__error_callback, self.__done_callback
                    )
        except KeyboardInterrupt:

            LOGGER.warning("Keyboard interrupt detected, cleaning up...")
            print("\n⚠️  Keyboard interrupt detected. Cleaning up processes...")
            if pool is not None:
                try:
                    pool.close()
                    pool.terminate()
                    pool.join()
                except Exception as cleanup_error:
                    LOGGER.error(f"Error during cleanup: {cleanup_error}")
            raise
        except Exception as e:
            LOGGER.error(
                "error while running recursive decompose",
                extra={
                    "exception": str(e),
                    "stacktrace": traceback.format_exc(),
                },
            )
        finally:


            signal.signal(signal.SIGINT, old_handler)


            if pool is not None:
                try:
                    pool.close()
                    pool.join()
                except Exception:
                    pass


            LOGGER.info(
                "overall usage",
                extra={
                    "duration_millis": self.result.usage.duration_millis,
                    "num_input_tokens": self.result.usage.num_input_tokens,
                    "num_output_tokens": self.result.usage.num_output_tokens,
                    "num_tokens": self.result.usage.num_tokens,
                    "num_requests": self.result.usage.num_requests,
                },
            )
            self.result.write()
            self._write_time_budget_report()
            self._print_time_budget_summary()


            print("\n" + "="*80)
            print("📊 FINAL RESULTS")
            print("="*80)

            num_success = sum(1 for proof in self.proofs.values() if proof is not None)
            num_total = len(self.filtered_dataset)
            success_rate = num_success / num_total * 100 if num_total > 0 else 0

            print(f"✅ Success: {num_success}/{num_total} ({success_rate:.1f}%)")
            print(f"❌ Failed:  {num_total - num_success}/{num_total} ({100-success_rate:.1f}%)")


            leaf_solved_total = sum(1 for ex in self.filtered_dataset if self.leaf_solved.get(ex))
            leaf_solved_but_failed = sum(
                1
                for ex in self.filtered_dataset
                if self.leaf_solved.get(ex) and self.proofs.get(ex) is None
            )
            print(f"\n🍃 Leaf-solved (DFS closed): {leaf_solved_total}/{num_total}")
            print(f"⚠️  Leaf-solved but final verification failed: {leaf_solved_but_failed}/{num_total}")


            ref_trig = int(getattr(self, "refine_candidate_triggered", 0) or 0)
            ref_succ = int(getattr(self, "refine_candidate_succeeded", 0) or 0)
            ref_calls = int(getattr(self, "refine_candidate_llm_calls", 0) or 0)
            if ref_trig > 0:
                ref_rate = ref_succ / ref_trig * 100.0
                print(f"\n🔧 Candidate-proof refinement: {ref_succ}/{ref_trig} ({ref_rate:.1f}%) | LLM calls: {ref_calls}")
            else:
                print(f"\n🔧 Candidate-proof refinement: 0/0 (N/A) | LLM calls: {ref_calls}")

            print(f"\n⏱️  Total time: {self.result.usage.duration_millis/1000:.1f}s")
            print(f"🔢 Total tokens: {self.result.usage.num_tokens}")
            print(f"📤 Requests: {self.result.usage.num_requests}")

            if num_success > 0:
                print(f"\n🎯 Successful examples:")
                for example in sorted(self.filtered_dataset, key=lambda x: x.name):
                    if self.proofs.get(example) is not None:
                        proof_len = len(self.proofs[example])
                        print(f"  ✅ {example.name} ({proof_len} chars)")

            if num_total - num_success > 0:
                print(f"\n❌ Failed examples:")
                for example in sorted(self.filtered_dataset, key=lambda x: x.name):
                    if example in self.proofs and self.proofs[example] is None:
                        leaf_mark = " (leaf_solved)" if self.leaf_solved.get(example) else ""
                        print(f"  ❌ {example.name}{leaf_mark}")

            print("\n" + "="*80 + "\n")

    def log_info(self):

        self.__setup_logging()

        print("# Recursive Decompose Evaluation")
        print(f"uuid: {self.uuid}")
        print(f"dataset: {self.dataset_name}")
        print(f"lemmas: {self.lemmas}")
        print(f"lemma context: {self.lemma_context}")
        print(f"enable hammer: {self.enable_hammer}")
        print(f"hammer timeout: {self.hammer_timeout}s")
        print(f"max recursion depth: {self.max_recursion_depth}")
        print(f"rollout: {self.rollout}")
        print(f"max requests per example: {self.max_requests_per_example}")
        print(f"max minutes per example: {self.max_minutes_per_example}")
        print(f"time budget checkpoints minutes: {self.time_budget_checkpoints_minutes}")
        print(f"use direct-proof prompt: {self.use_direct_proof_prompt}")
        print(f"only direct proof: {self.only_direct_proof}")
        print(f"enable refinement: {self.enable_refinement}")
        print(f"enable decomposition difficulty ranking: {self.enable_decomposition_difficulty_ranking}")
        print(f"model: {self.model}")
        print(f"difficulty_model_path: {self.difficulty_model_path}")
        print()

        print("## Results")
        num_success = sum(1 for proof in self.proofs.values() if proof is not None)
        num_total = len(self.filtered_dataset)
        print(f"Success rate: {num_success}/{num_total} = {num_success/num_total*100:.1f}%")
        print()

        print("### Successes:")
        for example in sorted(self.filtered_dataset, key=lambda x: x.name):
            if self.proofs.get(example) is not None:
                print(f"  ✅ {example.name}")
        print()

        print("### Failures:")
        for example in sorted(self.filtered_dataset, key=lambda x: x.name):
            if example in self.proofs and self.proofs[example] is None:
                print(f"  ❌ {example.name}")
        print()

        print("## Usage")
        print(f"num_tokens: {self.result.usage.num_tokens}")
        print(f"num_input_tokens: {self.result.usage.num_input_tokens}")
        print(f"num_output_tokens: {self.result.usage.num_output_tokens}")
        print(f"num_requests: {self.result.usage.num_requests}")
        print(f"duration_millis: {self.result.usage.duration_millis}")
        print()

        self._print_time_budget_summary()

        LOGGER.info(
            "recursive decompose eval",
            extra={
                "uuid": self.uuid,
                "dataset": self.dataset_name,
                "lemma_context": self.lemma_context,
                "success_rate": f"{num_success}/{num_total}",
            },
        )

    def output_evaluation(self):

        results_dict = {
            example.name: self.proofs.get(example) is not None
            for example in self.filtered_dataset
        }

        output_path = self.directory_path / "results.json"
        with open(output_path, "w") as f:
            json.dump(results_dict, f, indent=2)

        print(f"Wrote results to {output_path}")
        LOGGER.info(
            f"wrote results to json at {output_path}",
            extra={"output_path": str(output_path)},
        )


        num_success = sum(1 for v in results_dict.values() if v)
        num_total = len(results_dict)

        time_budget_summary = self._write_time_budget_report()

        stats = {
            "success": num_success,
            "total": num_total,
            "success_rate": num_success / num_total if num_total > 0 else 0,
            "time_budget_summary": time_budget_summary,
            "refinement": {
                "candidate_proof": {
                    "triggered": int(getattr(self, "refine_candidate_triggered", 0) or 0),
                    "llm_calls": int(getattr(self, "refine_candidate_llm_calls", 0) or 0),
                    "succeeded": int(getattr(self, "refine_candidate_succeeded", 0) or 0),
                    "success_rate": (
                        (float(getattr(self, "refine_candidate_succeeded", 0) or 0)
                        / float(getattr(self, "refine_candidate_triggered", 0) or 1))
                        if int(getattr(self, "refine_candidate_triggered", 0) or 0) > 0
                        else None
                    ),
                }
            },
            "config": {
                "dataset": self.dataset_name,
                "lemma_context": self.lemma_context,
                "enable_hammer": self.enable_hammer,
                "hammer_timeout": self.hammer_timeout,
                "max_recursion_depth": self.max_recursion_depth,
                "rollout": self.rollout,
                "max_requests_per_example": self.max_requests_per_example,
                "max_minutes_per_example": self.max_minutes_per_example,
                "time_budget_checkpoints_minutes": self.time_budget_checkpoints_minutes,
                "use_direct_proof_prompt": self.use_direct_proof_prompt,
                "only_direct_proof": self.only_direct_proof,
                "enable_refinement": self.enable_refinement,
                "enable_decomposition_difficulty_ranking": self.enable_decomposition_difficulty_ranking,
                "enable_llm_decomposition_ranking": self.enable_llm_decomposition_ranking,
                "ranking_strategy": self.ranking_strategy,
                "ranking_aggregation": self.ranking_aggregation,
                "ranking_random_seed": self.ranking_random_seed,
                "online_top_b": self.online_top_b,
                "online_try_all_topb": self.online_try_all_topb,
                "exec_budget_b": 1,
                "trace_enabled": self.trace_enabled,
                "trace_dir": self.trace_dir,
                "trace_run_id": self.trace_run_id,
                "trace_write_intros_state": self.trace_write_intros_state,
                "model": self.model,
                "difficulty_model_path": self.difficulty_model_path,
            },
        }

        stats_path = self.directory_path / "stats.json"
        with open(stats_path, "w") as f:
            json.dump(stats, f, indent=2)

        print(f"Wrote stats to {stats_path}")

    def __get_multiprocessing_tasks(self) -> t.List[t.Tuple[ProcessFn, ProcessArg]]:

        tasks = []
        for example in self.filtered_dataset:

            if example in self.proofs:
                continue

            trace_dir = None
            if self.trace_enabled:
                base_dir = Path(self.trace_dir) if self.trace_dir else (self.directory_path / "trace")
                trace_dir = str((base_dir / example.name).resolve())

            task_argument = (
                example,
                self.directory_path,
                self.lemma_context,
                self.enable_hammer,
                self.hammer_timeout,
                self.max_recursion_depth,
                self.model,
                self.rollout,
                self.max_requests_per_example,
                self.use_direct_proof_prompt,
                self.only_direct_proof,
                self.enable_refinement,
                self.enable_decomposition_difficulty_ranking,
                self.enable_llm_decomposition_ranking,
                self.difficulty_model_path,
                self.ranking_strategy,
                self.ranking_aggregation,
                self.ranking_random_seed,
                self.online_top_b,
                self.online_try_all_topb,
                self.trace_enabled,
                trace_dir,
                self.trace_run_id,
                self.trace_write_intros_state,
                self.max_minutes_per_example,
            )
            tasks.append((run_recursive_decompose_for_example_tuple, (task_argument,)))

        return tasks

    def __setup_logging(self):

        setup_logger_tqdm(
            self.result.log_file_path,
            formatter=jsonlogger.JsonFormatter(
                "%(asctime)s %(levelname)s %(name)s: %(message)s",
                "%Y-%m-%d %H:%M:%S",
                rename_fields={
                    "asctime": "timestamp",
                    "levelname": "level",
                },
            ),
        )


        import logging
        logging.getLogger("quarry").setLevel(logging.WARNING)
        logging.getLogger("quarry.coq_serapy_util").setLevel(logging.WARNING)
        logging.getLogger("quarry.strategy").setLevel(logging.WARNING)


        logging.getLogger("anthropic").setLevel(logging.WARNING)
        logging.getLogger("anthropic._base_client").setLevel(logging.WARNING)
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)

    def __error_callback(self, e):

        LOGGER.error(
            f"error in process pool: {e}",
            extra={"error": str(e)},
        )

    def _write_proof_artifacts(self, example: Example, proof: str) -> None:

        profile = get_coq_runtime_profile(
            str(example.location.coq_version),
            enable_hammer=bool(self.enable_hammer),
        )
        stem = self.directory_path / example.name

        proof_path = Path(f"{stem}.proof.txt")
        preamble_path = Path(f"{stem}.proof.preamble.v")
        replay_suffix_path = Path(f"{stem}.proof.replay-suffix.v")
        metadata_path = Path(f"{stem}.proof.meta.json")

        proof_path.write_text(proof, encoding="utf-8")
        preamble_path.write_text(profile.verification_preamble + "\n", encoding="utf-8")
        replay_suffix_path.write_text(
            profile.verification_preamble + "\n\n" + proof.rstrip() + "\n",
            encoding="utf-8",
        )

        metadata = {
            **profile.to_json(),
            "example_name": example.name,
            "project_name": example.location.project_name,
            "file_name": example.location.file_name,
            "lemma_name": example.location.lemma_name,
            "proof_file": proof_path.name,
            "preamble_file": preamble_path.name,
            "replay_suffix_file": replay_suffix_path.name,
            "replay_instructions": (
                "Append replay_suffix_file to the original source prefix immediately "
                "before the target theorem declaration."
            ),
        }
        metadata_path.write_text(
            json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def __done_callback(
        self, fn_result: t.Tuple[Example, t.Optional[str], Usage, bool, t.Dict[str, t.Any], t.Dict[str, t.Any]]
    ):

        example, proof, usage, leaf_solved, refinement_stats, run_metadata = fn_result
        LOGGER.info(
            f"done with example: {example.name}, success: {proof is not None}, leaf_solved: {leaf_solved}"
        )

        self.result.usage.add_child(usage)
        self.proofs[example] = proof
        self.leaf_solved[example] = bool(leaf_solved)


        self.result.successful_examples = [
            ex for ex in self.result.successful_examples if ex != example
        ]
        self.result.failed_examples = [
            ex for ex in self.result.failed_examples if ex != example
        ]
        if proof is not None:
            self.result.successful_examples.append(example)
        else:
            self.result.failed_examples.append(example)
        if run_metadata:
            self.example_time_outcomes[example.name] = {
                **run_metadata,
                "status": "completed",
            }


        cand = t.cast(t.Dict[str, t.Any], (refinement_stats or {}).get("candidate_proof", {}))
        self.refine_candidate_triggered += int(cand.get("triggered", 0) or 0)
        self.refine_candidate_llm_calls += int(cand.get("llm_calls", 0) or 0)
        self.refine_candidate_succeeded += int(cand.get("succeeded", 0) or 0)


        if proof is not None:
            self._write_proof_artifacts(example, proof)

        LOGGER.info("usage so far", extra={"usage": self.result.usage})
        self.result.write()
        self._write_time_budget_report()

    def __load_from_files(self):

        self.result = Result(
            self.name, containing_directory=str(RESULTS_DIR), uuid=self.uuid
        )

        self.proofs = {}
        self.leaf_solved = {}


        self.refine_candidate_triggered: int = 0
        self.refine_candidate_llm_calls: int = 0
        self.refine_candidate_succeeded: int = 0

        if not self.directory_path.exists():
            return


        for example in self.filtered_dataset:

            self.leaf_solved[example] = False
            proof_path = self.directory_path / f"{example.name}.proof.txt"
            if proof_path.exists():
                try:
                    with open(proof_path, "r") as f:
                        self.proofs[example] = f.read()
                except Exception as e:
                    LOGGER.error(
                        f"error while reading proof for {example}",
                        extra={
                            "exception": str(e),
                            "stacktrace": traceback.format_exc(),
                        },
                    )


        self.result.successful_examples = [
            example
            for example in self.filtered_dataset
            if self.proofs.get(example) is not None
        ]
        self.result.failed_examples = [
            example
            for example in self.filtered_dataset
            if self.proofs.get(example) is None
        ]

        loaded_budgets, loaded_outcomes = load_time_budget_report(self.directory_path)
        if not self.time_budget_checkpoints_minutes:
            self.time_budget_checkpoints_minutes = loaded_budgets
            self.max_minutes_per_example = max_time_budget_minutes(loaded_budgets)
        self.example_time_outcomes = loaded_outcomes


        usage_path = self.directory_path / "usage.json"
        if usage_path.exists():
            try:
                with open(usage_path, "r") as f:
                    self.result.usage = Usage.from_json(json.load(f))
            except Exception as e:
                LOGGER.error(
                    f"error while reading usage from {usage_path}",
                    extra={
                        "exception": str(e),
                        "stacktrace": traceback.format_exc(),
                    },
                )


def _normalize_statement(stmt: str) -> str:
    return re.sub(r"\s+", " ", (stmt or "")).strip()


def _resolve_difficulty_model_path(raw: t.Optional[str]) -> t.Optional[str]:
    if not raw:
        return None
    p = Path(str(raw)).expanduser()
    if p.exists():
        return str(p)
    repo_root = Path(__file__).resolve().parents[3]
    p2 = repo_root / p
    if p2.exists():
        return str(p2)
    return None


def _filter_model_weights(
    weights: t.Dict[str, t.Any],
    allowed_features: t.Optional[t.Sequence[str]],
) -> t.Dict[str, float]:
    if not allowed_features:
        return {k: float(v) for k, v in weights.items()}
    allowed = {str(x).strip() for x in allowed_features if str(x).strip()}
    if not allowed:
        return {k: float(v) for k, v in weights.items()}

    out: t.Dict[str, float] = {}
    for k, v in weights.items():
        name = str(k)
        if "*" in name:
            parts = name.split("*")
            if all(p in allowed for p in parts):
                out[name] = float(v)
            continue
        if name in allowed:
            out[name] = float(v)
    return out


def _load_difficulty_model_for_offline(
    difficulty_mode: t.Optional[str],
    difficulty_features: t.Optional[t.Sequence[str]] = None,
) -> t.Optional[t.Dict[str, t.Any]]:
    if not difficulty_mode:
        return None
    resolved = _resolve_difficulty_model_path(difficulty_mode)
    if resolved is None:
        raise ValueError("difficulty_mode must be a JSON path to a learned model for offline replay")

    with open(resolved, "r", encoding="utf-8") as f:
        model = json.load(f)

    if not isinstance(model, dict) or "weights" not in model:
        raise ValueError("invalid difficulty model json: missing 'weights'")

    if int(model.get("feature_version", -1)) != int(WLEARN_FEATURE_VERSION):
        LOGGER.warning(
            "difficulty model feature_version mismatch; offline scores may degrade"
        )

    weights = t.cast(t.Dict[str, t.Any], model.get("weights") or {})
    model["weights"] = _filter_model_weights(weights, difficulty_features)
    model["_resolved_path"] = resolved
    model["_features_filter"] = list(difficulty_features) if difficulty_features else None
    return t.cast(t.Dict[str, t.Any], model)


def _build_candidate_scores_offline(
    difficulties: t.List[float],
    *,
    aggregation: str,
) -> t.Dict[str, t.Any]:
    if not difficulties:
        return {
            "max_difficulty": 0.0,
            "total_difficulty": 0.0,
            "avg_difficulty": 0.0,
            "std_difficulty": 0.0,
            "num_lemmas": 0,
            "lemma_difficulties": [],
            "aggregation": aggregation,
            "aggregation_score": 0.0,
        }

    max_diff = max(difficulties)
    total_diff = sum(difficulties)
    avg_diff = total_diff / len(difficulties)
    variance = sum((d - avg_diff) ** 2 for d in difficulties) / len(difficulties)
    std_diff = variance ** 0.5

    if aggregation == "mean":
        agg = avg_diff
    elif aggregation == "sum":
        agg = total_diff
    else:
        agg = max_diff

    return {
        "max_difficulty": float(max_diff),
        "total_difficulty": float(total_diff),
        "avg_difficulty": float(avg_diff),
        "std_difficulty": float(std_diff),
        "num_lemmas": len(difficulties),
        "lemma_difficulties": difficulties,
        "aggregation": aggregation,
        "aggregation_score": float(agg),
    }


def _features_from_trace_intros(
    *,
    lemma_stmt: str,
    intros_state: t.Optional[t.Dict[str, t.Any]],
) -> t.Dict[str, float]:
    feats: t.Dict[str, float] = {k: 0.0 for k in WLEARN_FEATURE_NAMES}

    if intros_state:
        hyps = t.cast(t.List[str], intros_state.get("hyps") or [])
        goal = str(intros_state.get("goal") or "")
        goals = t.cast(t.List[str], intros_state.get("goals") or [])
        num_goals_raw = int(intros_state.get("num_goals") or len(goals) or 1)
        num_goals = max(1, num_goals_raw)
        feats.update(
            wlearn_features_from_hyps_goal(
                hyps,
                goal,
                num_goals=num_goals,
                goals=goals,
            )
        )
    else:
        feats["num_goals"] = 1.0

    feats.update(wlearn_features_from_statement(lemma_stmt))
    return feats


def _difficulty_score_from_trace(
    *,
    lemma_stmt: str,
    intros_state: t.Optional[t.Dict[str, t.Any]],
    model: t.Dict[str, t.Any],
) -> float:
    feats = _features_from_trace_intros(
        lemma_stmt=lemma_stmt,
        intros_state=intros_state,
    )
    return score_sublemma_features(feats, model)


def _collect_node_intros_map(nodes_by_id: t.Dict[str, t.Dict[str, t.Any]]) -> t.Dict[str, t.Dict[str, t.Any]]:
    out: t.Dict[str, t.Dict[str, t.Any]] = {}
    for node in nodes_by_id.values():
        stmt = str(node.get("goal_statement") or "")
        norm = _normalize_statement(stmt)
        if not norm:
            continue
        ist = node.get("intros_state")
        if ist is not None:
            out[norm] = ist
    return out


def _resolve_lemma_intros_state(
    *,
    lemma_stmt: str,
    candidate: t.Dict[str, t.Any],
    node_intros_map: t.Dict[str, t.Dict[str, t.Any]],
) -> t.Optional[t.Dict[str, t.Any]]:
    lemma_norm = _normalize_statement(lemma_stmt)
    if not lemma_norm:
        return None

    lemma_intros_states = candidate.get("lemma_intros_states") or []
    for item in lemma_intros_states:
        stmt = _normalize_statement(str(item.get("statement") or ""))
        if stmt and stmt == lemma_norm:
            return t.cast(t.Optional[t.Dict[str, t.Any]], item.get("intros_state"))

    return node_intros_map.get(lemma_norm)


def offline_eval_from_trace(
    *,
    trace_dir: str,
    ranking_strategy: str = "weighted",
    ranking_aggregation: str = "max",
    ranking_random_seed: int = 0,
    budget_b: int = 1,
    random_over: str = "valid",
    difficulty_mode: t.Optional[str] = None,
    difficulty_features: t.Optional[t.Sequence[str]] = None,
    recompute_scores: bool = False,
    output_path: t.Optional[str] = None,
) -> t.Dict[str, t.Any]:
    trace_path = Path(trace_dir).expanduser().resolve()
    candidates_path = trace_path / "candidates.jsonl"
    if not candidates_path.exists():
        raise FileNotFoundError(f"candidates.jsonl not found under {trace_path}")

    candidates_by_node: t.Dict[str, t.List[t.Dict[str, t.Any]]] = {}
    candidate_by_id: t.Dict[str, t.Dict[str, t.Any]] = {}

    with open(candidates_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue

            record_type = rec.get("record_type") or "candidate"
            if record_type == "candidate":
                node_id = rec.get("node_id")
                if not node_id:
                    continue
                candidates_by_node.setdefault(node_id, []).append(rec)
                cid = rec.get("candidate_id")
                if cid:
                    candidate_by_id[cid] = rec
            elif record_type == "score":
                cid = rec.get("candidate_id")
                if not cid:
                    continue
                if cid not in candidate_by_id:
                    candidate_by_id[cid] = {"candidate_id": cid}
                candidate_by_id[cid]["scores"] = rec.get("scores")

    model = None
    node_intros_map: t.Dict[str, t.Dict[str, t.Any]] = {}
    if recompute_scores or difficulty_mode:
        model = _load_difficulty_model_for_offline(difficulty_mode, difficulty_features)
        if model is None:
            raise ValueError("recompute_scores requires a valid --difficulty-mode model path")

        nodes_path = trace_path / "nodes.jsonl"
        if nodes_path.exists():
            nodes_by_id: t.Dict[str, t.Dict[str, t.Any]] = {}
            with open(nodes_path, "r", encoding="utf-8") as f_nodes:
                for line in f_nodes:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    record_type = rec.get("record_type") or "node"
                    if record_type != "node":
                        continue
                    node_id = rec.get("node_id")
                    if not node_id:
                        continue
                    nodes_by_id[node_id] = rec
            node_intros_map = _collect_node_intros_map(nodes_by_id)

        for cands in candidates_by_node.values():
            for cand in cands:
                lemmas = [str(x).strip() for x in (cand.get("lemmas") or []) if str(x).strip()]
                difficulties: t.List[float] = []
                for stmt in lemmas:
                    ist = _resolve_lemma_intros_state(
                        lemma_stmt=stmt,
                        candidate=cand,
                        node_intros_map=node_intros_map,
                    )
                    difficulties.append(
                        _difficulty_score_from_trace(
                            lemma_stmt=stmt,
                            intros_state=ist,
                            model=t.cast(t.Dict[str, t.Any], model),
                        )
                    )
                cand["scores"] = _build_candidate_scores_offline(
                    difficulties,
                    aggregation=ranking_aggregation,
                )

    def _aggregation_score(scores: t.Dict[str, t.Any]) -> float:
        if not scores:
            return float("inf")
        diffs = scores.get("lemma_difficulties")
        if diffs:
            vals = [float(x) for x in diffs]
            if ranking_aggregation == "mean":
                return float(sum(vals) / len(vals))
            if ranking_aggregation == "sum":
                return float(sum(vals))
            return float(max(vals))
        if scores.get("aggregation") in (None, ranking_aggregation) and scores.get("aggregation_score") is not None:
            return float(scores.get("aggregation_score"))
        return float("inf")

    def _sorted_candidates(cands: t.List[t.Dict[str, t.Any]]) -> t.List[t.Dict[str, t.Any]]:
        return sorted(
            cands,
            key=lambda c: (
                _aggregation_score(c.get("scores") or {}),
                float((c.get("scores") or {}).get("std_difficulty", 0.0)),
                float((c.get("scores") or {}).get("total_difficulty", 0.0)),
            ),
        )

    num_nodes = 0
    total_candidates = 0
    total_valid = 0
    oracle_valid = 0
    policy_valid = 0
    missing_scores_nodes = 0

    per_node: t.List[t.Dict[str, t.Any]] = []

    for node_id, cands in candidates_by_node.items():
        num_nodes += 1
        total_candidates += len(cands)
        valid_cands = [c for c in cands if c.get("is_valid")]
        total_valid += len(valid_cands)
        oracle_valid += 1 if len(valid_cands) > 0 else 0

        if ranking_strategy == "random":
            pool = valid_cands if random_over == "valid" else cands
            rng = random.Random(int(ranking_random_seed))
            shuffled = list(pool)
            rng.shuffle(shuffled)
            chosen = shuffled[: max(int(budget_b), 1)]
            policy = 1 if any(c.get("is_valid") for c in chosen) else 0
        else:
            scored = [c for c in valid_cands if (c.get("scores") or {}).get("aggregation_score") is not None]
            if not scored and valid_cands:
                missing_scores_nodes += 1
            ordered = _sorted_candidates(scored) if scored else []
            chosen = ordered[: max(int(budget_b), 1)]
            policy = 1 if chosen else 0

        policy_valid += policy
        per_node.append(
            {
                "node_id": node_id,
                "total_candidates": len(cands),
                "valid_candidates": len(valid_cands),
                "policy_valid": policy,
            }
        )

    summary = {
        "trace_dir": str(trace_path),
        "ranking_strategy": ranking_strategy,
        "ranking_aggregation": ranking_aggregation,
        "ranking_random_seed": ranking_random_seed,
        "budget_b": budget_b,
        "random_over": random_over,
        "difficulty_model_path": (model or {}).get("_resolved_path") if model else None,
        "difficulty_features": (model or {}).get("_features_filter") if model else None,
        "recompute_scores": bool(recompute_scores or difficulty_mode),
        "num_nodes": num_nodes,
        "total_candidates": total_candidates,
        "valid_rate": (total_valid / total_candidates) if total_candidates > 0 else 0.0,
        "oracle_valid_rate": (oracle_valid / num_nodes) if num_nodes > 0 else 0.0,
        "policy_valid_rate": (policy_valid / num_nodes) if num_nodes > 0 else 0.0,
        "missing_scores_nodes": missing_scores_nodes,
        "per_node": per_node,
    }

    out_path = Path(output_path) if output_path else (trace_path / "offline_eval.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    return summary


def offline_replay_from_trace(
    *,
    trace_dir: str,
    ranking_strategy: str = "weighted",
    ranking_aggregation: str = "max",
    ranking_random_seed: int = 0,
    budget_b: int = 1,
    random_over: str = "valid",
    max_depth: t.Optional[int] = None,
    assume_missing_as_solved: bool = False,
    difficulty_mode: t.Optional[str] = None,
    difficulty_features: t.Optional[t.Sequence[str]] = None,
    recompute_scores: bool = False,
    output_path: t.Optional[str] = None,
) -> t.Dict[str, t.Any]:
    trace_path = Path(trace_dir).expanduser().resolve()

    def _collect_trace_dirs(root: Path) -> t.List[Path]:
        if (root / "candidates.jsonl").exists():
            return [root]
        dirs: t.List[Path] = []
        if root.exists():
            for child in root.iterdir():
                if child.is_dir() and (child / "candidates.jsonl").exists():
                    dirs.append(child)
        return sorted(dirs)

    trace_dirs = _collect_trace_dirs(trace_path)
    if not trace_dirs:
        raise FileNotFoundError(f"no trace directories found under {trace_path}")

    examples: t.List[t.Dict[str, t.Any]] = []
    total_examples = 0
    total_solved = 0
    total_missing_nodes = 0
    total_missing_children = 0
    total_missing_scores_nodes = 0
    total_missing_candidate_nodes = 0
    total_cycles = 0
    total_nodes_multi_valid = 0
    total_nodes_multi_outcome = 0
    total_pairwise_usable_nodes = 0

    abort_outcome_markers = (
        "timeout",
        "time_budget",
        "budget_exhausted",
        "aborted",
        "cancelled",
        "skipped",
    )
    dup_outcome_re = re.compile(r"aborted_duplicate_of_r(\d+)", flags=re.IGNORECASE)

    def _is_aborted_outcome(orec: t.Dict[str, t.Any]) -> bool:
        if orec.get("aborted") is True:
            return True
        txt = f"{orec.get('status', '')} {orec.get('note', '')}".lower()
        return any(m in txt for m in abort_outcome_markers)

    def _resolve_direct_outcome(
        cand: t.Dict[str, t.Any],
        node_cands: t.List[t.Dict[str, t.Any]],
        outcomes_map: t.Dict[str, t.Dict[str, t.Any]],
    ) -> t.Optional[t.Dict[str, t.Any]]:
        cid = cand.get("candidate_id")
        if not cid or cid not in outcomes_map:
            return None
        orec = outcomes_map[cid]
        if not _is_aborted_outcome(orec):
            return orec
        m = dup_outcome_re.search(str(orec.get("note") or ""))
        if not m:
            return None
        ref_ridx = int(m.group(1))
        for sib in node_cands:
            if int(sib.get("response_idx", -1) or -1) == ref_ridx:
                scid = sib.get("candidate_id")
                if scid and scid in outcomes_map and not _is_aborted_outcome(outcomes_map[scid]):
                    return outcomes_map[scid]
        return None

    model = None
    if recompute_scores or difficulty_mode:
        model = _load_difficulty_model_for_offline(difficulty_mode, difficulty_features)
        if model is None:
            raise ValueError("recompute_scores requires a valid --difficulty-mode model path")

    for ex_dir in trace_dirs:
        candidates_path = ex_dir / "candidates.jsonl"
        nodes_path = ex_dir / "nodes.jsonl"
        if not candidates_path.exists():
            continue

        if not nodes_path.exists():
            examples.append(
                {
                    "trace_dir": str(ex_dir),
                    "error": "nodes.jsonl not found",
                }
            )
            continue

        nodes_by_id: t.Dict[str, t.Dict[str, t.Any]] = {}
        index_by_key: t.Dict[t.Tuple[str, int, str], str] = {}
        index_by_stmt: t.Dict[t.Tuple[str, str], t.List[str]] = {}

        with open(nodes_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                record_type = rec.get("record_type") or "node"
                if record_type != "node":
                    continue

                node_id = rec.get("node_id")
                if not node_id:
                    continue

                stmt = rec.get("goal_statement") or rec.get("goal_statement_raw") or ""
                depth = int(rec.get("depth") or 0)
                example_name = (
                    rec.get("example_name")
                    or rec.get("problem_id")
                    or rec.get("lemma_name")
                    or ex_dir.name
                )
                norm = _normalize_statement(stmt)
                if not norm:
                    continue

                nodes_by_id[node_id] = {
                    "node_id": node_id,
                    "goal_statement": stmt,
                    "depth": depth,
                    "example_name": example_name,
                    "intros_state": rec.get("intros_state"),
                }

                key = (example_name, depth, norm)
                index_by_key[key] = node_id
                index_by_stmt.setdefault((example_name, norm), []).append(node_id)

        for (ex_name, stmt_norm), ids in index_by_stmt.items():
            index_by_stmt[(ex_name, stmt_norm)] = sorted(
                ids,
                key=lambda nid: int(nodes_by_id.get(nid, {}).get("depth", 0)),
            )

        candidates_by_node: t.Dict[str, t.List[t.Dict[str, t.Any]]] = {}
        candidates_by_node_id_map: t.Dict[str, t.Dict[str, t.Dict[str, t.Any]]] = {}
        candidate_by_id: t.Dict[str, t.Dict[str, t.Any]] = {}
        outcomes_by_id: t.Dict[str, t.Dict[str, t.Any]] = {}
        final_verify_status: t.Optional[bool] = None
        final_verify_root_cid: t.Optional[str] = None

        with open(candidates_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue

                record_type = rec.get("record_type") or "candidate"
                if record_type == "candidate":
                    node_id = rec.get("node_id")
                    if not node_id:
                        continue
                    cid = rec.get("candidate_id")
                    if cid:
                        node_map = candidates_by_node_id_map.setdefault(node_id, {})
                        old_scores = (node_map.get(cid) or candidate_by_id.get(cid) or {}).get("scores")
                        if old_scores is not None and rec.get("scores") is None:
                            rec["scores"] = old_scores
                        node_map[cid] = rec
                        candidate_by_id[cid] = rec
                    else:
                        candidates_by_node.setdefault(node_id, []).append(rec)
                elif record_type == "score":
                    cid = rec.get("candidate_id")
                    if not cid:
                        continue
                    if cid not in candidate_by_id:
                        candidate_by_id[cid] = {"candidate_id": cid}
                    candidate_by_id[cid]["scores"] = rec.get("scores")
                elif record_type == "outcome":
                    cid = rec.get("candidate_id")
                    if cid:
                        outcomes_by_id[cid] = rec
                elif record_type == "final_verify":
                    if rec.get("verified") is not None:
                        final_verify_status = bool(rec.get("verified"))
                        final_verify_root_cid = rec.get("root_candidate_id")

        for node_id, node_map in candidates_by_node_id_map.items():
            candidates_by_node.setdefault(node_id, []).extend(node_map.values())

        for node_id, cands in candidates_by_node.items():
            for cand in cands:
                cid = cand.get("candidate_id")
                if cid and cid in candidate_by_id:
                    scores = candidate_by_id[cid].get("scores")
                    if scores is not None:
                        cand["scores"] = scores

        ex_nodes_multi_valid = 0
        ex_nodes_multi_outcome = 0
        ex_pairwise_usable_nodes = 0
        for cands in candidates_by_node.values():
            valids = [c for c in cands if c.get("is_valid")]
            if len(valids) >= 2:
                ex_nodes_multi_valid += 1
            non_aborted = [
                outcomes_by_id[c["candidate_id"]]
                for c in valids
                if c.get("candidate_id") in outcomes_by_id
                and not _is_aborted_outcome(outcomes_by_id[c["candidate_id"]])
            ]
            if len(non_aborted) >= 2:
                ex_nodes_multi_outcome += 1
                if any(o.get("success") is True for o in non_aborted) and any(
                    o.get("success") is False for o in non_aborted
                ):
                    ex_pairwise_usable_nodes += 1

        if model is not None:
            node_intros_map = _collect_node_intros_map(nodes_by_id)
            for cands in candidates_by_node.values():
                for cand in cands:
                    lemmas = [str(x).strip() for x in (cand.get("lemmas") or []) if str(x).strip()]
                    difficulties: t.List[float] = []
                    for stmt in lemmas:
                        ist = _resolve_lemma_intros_state(
                            lemma_stmt=stmt,
                            candidate=cand,
                            node_intros_map=node_intros_map,
                        )
                        difficulties.append(
                            _difficulty_score_from_trace(
                                lemma_stmt=stmt,
                                intros_state=ist,
                                model=t.cast(t.Dict[str, t.Any], model),
                            )
                        )
                    cand["scores"] = _build_candidate_scores_offline(
                        difficulties,
                        aggregation=ranking_aggregation,
                    )

        if not nodes_by_id:
            examples.append(
                {
                    "trace_dir": str(ex_dir),
                    "error": "no nodes found in nodes.jsonl",
                }
            )
            continue

        example_name = next(iter(nodes_by_id.values())).get("example_name", ex_dir.name)

        root_nodes = [nid for nid, n in nodes_by_id.items() if int(n.get("depth", 0)) == 0]
        if root_nodes:
            root_node_id = sorted(root_nodes)[0]
        else:
            root_node_id = min(nodes_by_id.keys(), key=lambda nid: nodes_by_id[nid].get("depth", 0))

        missing_scores_nodes = 0
        missing_nodes = 0
        missing_children = 0
        missing_candidate_nodes = 0
        cycles = 0
        candidate_attempts = 0
        visited_nodes: t.Set[str] = set()

        def _aggregation_score(scores: t.Dict[str, t.Any]) -> float:
            if not scores:
                return float("inf")
            diffs = scores.get("lemma_difficulties")
            if diffs:
                vals = [float(x) for x in diffs]
                if ranking_aggregation == "mean":
                    return float(sum(vals) / len(vals))
                if ranking_aggregation == "sum":
                    return float(sum(vals))
                return float(max(vals))
            if scores.get("aggregation") in (None, ranking_aggregation) and scores.get("aggregation_score") is not None:
                return float(scores.get("aggregation_score"))
            return float("inf")

        def _ordered_candidates(node_id: str) -> t.List[t.Dict[str, t.Any]]:
            nonlocal missing_scores_nodes
            cands = candidates_by_node.get(node_id, [])
            if ranking_strategy == "random":
                pool = [c for c in cands if c.get("is_valid")] if random_over == "valid" else list(cands)
                zero_valid = [
                    c for c in pool if c.get("is_valid") and not [s for s in (c.get("lemmas") or []) if str(s).strip()]
                ]
                rest = [c for c in pool if c not in zero_valid]
                rng = random.Random(int(ranking_random_seed))
                rng.shuffle(rest)
                return zero_valid + rest

            valid = [c for c in cands if c.get("is_valid")]
            if not valid:
                return []

            zero_valid = [
                c for c in valid if not [s for s in (c.get("lemmas") or []) if str(s).strip()]
            ]
            non_zero = [
                c for c in valid if [s for s in (c.get("lemmas") or []) if str(s).strip()]
            ]
            scored = [
                c
                for c in non_zero
                if (c.get("scores") or {}).get("aggregation_score") is not None
                or (c.get("scores") or {}).get("lemma_difficulties")
            ]
            if scored:
                return zero_valid + sorted(
                    scored,
                    key=lambda c: (
                        _aggregation_score(c.get("scores") or {}),
                        float((c.get("scores") or {}).get("std_difficulty", 0.0)),
                        float((c.get("scores") or {}).get("total_difficulty", 0.0)),
                        int(c.get("response_idx", 0) or 0),
                    ),
                )

            if non_zero:
                missing_scores_nodes += 1
            return zero_valid + non_zero

        def _find_child_node_id(parent_depth: int, lemma_stmt: str) -> t.Optional[str]:
            stmt_norm = _normalize_statement(lemma_stmt)
            if not stmt_norm:
                return None
            key = (example_name, int(parent_depth) + 1, stmt_norm)
            if key in index_by_key:
                return index_by_key[key]
            ids = index_by_stmt.get((example_name, stmt_norm)) or []
            if not ids:
                return None
            for nid in ids:
                if int(nodes_by_id.get(nid, {}).get("depth", 0)) >= int(parent_depth) + 1:
                    return nid
            return ids[0]

        chosen_root_cid: t.Optional[str] = None

        def _solve(node_id: str, depth: int, stack: t.Set[str]) -> bool:
            nonlocal missing_nodes, missing_children, missing_candidate_nodes, cycles, candidate_attempts, chosen_root_cid

            if node_id in stack:
                cycles += 1
                return False

            node = nodes_by_id.get(node_id)
            if not node:
                missing_nodes += 1
                return bool(assume_missing_as_solved)

            visited_nodes.add(node_id)

            if max_depth is not None and int(depth) > int(max_depth):
                return False

            ordered = _ordered_candidates(node_id)
            if not ordered:
                missing_candidate_nodes += 1
                return bool(assume_missing_as_solved)

            attempts = 0
            for cand in ordered:
                if attempts >= max(int(budget_b), 1):
                    break
                attempts += 1
                candidate_attempts += 1

                if not cand.get("is_valid"):
                    continue

                lemmas = [str(x).strip() for x in (cand.get("lemmas") or []) if str(x).strip()]
                if not lemmas:
                    if cand.get("is_valid") is True:
                        if node_id == root_node_id:
                            chosen_root_cid = cand.get("candidate_id")
                        return True
                    continue

                child_ids = [_find_child_node_id(depth, lemma_stmt) for lemma_stmt in lemmas]
                if all(cid_child is None for cid_child in child_ids):
                    direct_out = _resolve_direct_outcome(
                        cand, candidates_by_node.get(node_id, []), outcomes_by_id
                    )
                    if direct_out is not None:
                        if direct_out.get("success") is True:
                            if node_id == root_node_id:
                                chosen_root_cid = cand.get("candidate_id")
                            return True
                        continue

                ok = True
                for child_id in child_ids:
                    if not child_id:
                        missing_children += 1
                        if assume_missing_as_solved:
                            continue
                        ok = False
                        break
                    child_depth = int(nodes_by_id.get(child_id, {}).get("depth", depth + 1))
                    if not _solve(child_id, child_depth, stack | {node_id}):
                        ok = False
                        break

                if ok:
                    if node_id == root_node_id:
                        chosen_root_cid = cand.get("candidate_id")
                    return True

            return False

        solved = _solve(root_node_id, int(nodes_by_id[root_node_id].get("depth", 0)), set())
        if solved and final_verify_status is False:
            if final_verify_root_cid is None or chosen_root_cid == final_verify_root_cid:
                solved = False

        total_examples += 1
        if solved:
            total_solved += 1

        total_missing_nodes += missing_nodes
        total_missing_children += missing_children
        total_missing_scores_nodes += missing_scores_nodes
        total_missing_candidate_nodes += missing_candidate_nodes
        total_cycles += cycles
        total_nodes_multi_valid += ex_nodes_multi_valid
        total_nodes_multi_outcome += ex_nodes_multi_outcome
        total_pairwise_usable_nodes += ex_pairwise_usable_nodes

        examples.append(
            {
                "trace_dir": str(ex_dir),
                "example_name": example_name,
                "root_node_id": root_node_id,
                "root_depth": int(nodes_by_id[root_node_id].get("depth", 0)),
                "policy_solved": bool(solved),
                "nodes_total": len(nodes_by_id),
                "nodes_visited": len(visited_nodes),
                "candidates_total": sum(len(v) for v in candidates_by_node.values()),
                "candidate_attempts": candidate_attempts,
                "missing_nodes": missing_nodes,
                "missing_children": missing_children,
                "missing_scores_nodes": missing_scores_nodes,
                "missing_candidate_nodes": missing_candidate_nodes,
                "cycles": cycles,
                "nodes_multi_valid": ex_nodes_multi_valid,
                "nodes_multi_outcome": ex_nodes_multi_outcome,
                "pairwise_usable_nodes": ex_pairwise_usable_nodes,
            }
        )

    trace_is_dense = (total_nodes_multi_valid == 0) or (total_nodes_multi_outcome > 0)
    is_alt_policy = (
        ranking_aggregation != "max"
        or ranking_strategy != "weighted"
        or int(budget_b) > 1
        or bool(recompute_scores or difficulty_mode or difficulty_features)
    )
    non_dense_warning: t.Optional[str] = None
    if (not trace_is_dense) and (is_alt_policy or total_missing_children > 0):
        non_dense_warning = (
            f"{trace_path} uses sparse online traces "
            f"({total_nodes_multi_outcome}/{total_nodes_multi_valid} multi-candidate nodes have >=2 outcomes; "
            f"missing_children={total_missing_children}). "
            f"Counterfactual replay of alternative policies is one-sided on non-dense traces; "
            f"collect dense traces via `repro_tools/run_online_eval.py --online-top-b 8 --online-try-all-topb --trace` "
            f"for unbiased policy comparison."
        )
        LOGGER.warning(non_dense_warning)
        print(f"WARNING: {non_dense_warning}", file=sys.stderr)

    summary = {
        "trace_dir": str(trace_path),
        "ranking_strategy": ranking_strategy,
        "ranking_aggregation": ranking_aggregation,
        "ranking_random_seed": ranking_random_seed,
        "budget_b": budget_b,
        "random_over": random_over,
        "max_depth": max_depth,
        "assume_missing_as_solved": assume_missing_as_solved,
        "difficulty_model_path": (model or {}).get("_resolved_path") if model else None,
        "difficulty_features": (model or {}).get("_features_filter") if model else None,
        "recompute_scores": bool(recompute_scores or difficulty_mode),
        "num_examples": total_examples,
        "policy_solved_rate": (total_solved / total_examples) if total_examples > 0 else 0.0,
        "policy_solved": total_solved,
        "missing_nodes": total_missing_nodes,
        "missing_children": total_missing_children,
        "missing_scores_nodes": total_missing_scores_nodes,
        "missing_candidate_nodes": total_missing_candidate_nodes,
        "cycles": total_cycles,
        "nodes_multi_valid": total_nodes_multi_valid,
        "nodes_multi_outcome": total_nodes_multi_outcome,
        "pairwise_usable_nodes": total_pairwise_usable_nodes,
        "trace_is_dense": trace_is_dense,
        "warning": non_dense_warning,
        "examples": examples,
    }

    out_path = Path(output_path) if output_path else (trace_path / "offline_replay.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    return summary
