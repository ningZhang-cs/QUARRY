#!/usr/bin/env python3


import os
import sys
import json
import re
import argparse
import logging
import tempfile
import subprocess
from pathlib import Path
from typing import List, Dict, Tuple
from dataclasses import dataclass, asdict
from tqdm import tqdm
import numpy as np


try:
    from nltk.translate.bleu_score import sentence_bleu, SmoothingFunction
    import nltk

    try:
        nltk.data.find('tokenizers/punkt')
    except LookupError:
        nltk.download('punkt', quiet=True)
    NLTK_AVAILABLE = True
except ImportError:
    NLTK_AVAILABLE = False
    logging.warning("NLTK not available, BLEU scores will not be calculated")


try:
    from Levenshtein import distance as levenshtein_distance
    LEVENSHTEIN_AVAILABLE = True
except ImportError:
    LEVENSHTEIN_AVAILABLE = False
    logging.warning("python-Levenshtein not available, edit distance will not be calculated")


@dataclass
class EvaluationConfig:

    predictions_file: str = "results/predictions.jsonl"
    output_file: str = "results/evaluation_report.json"
    coqc_path: str = "coqc"
    coq_timeout: int = 30
    log_file: str = "logs/evaluation.log"


def setup_logging(log_file: str):

    os.makedirs(os.path.dirname(log_file), exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_file, encoding='utf-8'),
            logging.StreamHandler()
        ]
    )


class CoqVerifier:


    COMMON_HEADERS = """
From Coq Require Import Strings.String.
From Coq Require Import Lists.List.
From Coq Require Import Bool.Bool.
From Coq Require Import Arith.Arith.
From Coq Require Import Arith.PeanoNat.
From Coq Require Import ZArith.ZArith.
From Coq Require Import Lia.
From Coq Require Import Ring.
From Coq Require Import Field.
"""

    def __init__(self, coqc_path: str, timeout: int):
        self.coqc_path = coqc_path
        self.timeout = timeout

    def verify(self, implementation: str, specification: str, proof: str) -> Tuple[bool, str]:

        full_code = self.COMMON_HEADERS + "\n\n" + implementation + "\n\n" + specification + "\n\n" + proof

        with tempfile.NamedTemporaryFile(mode='w', suffix='.v', delete=False, encoding='utf-8') as f:
            f.write(full_code)
            temp_file = f.name

        try:
            result = subprocess.run(
                [self.coqc_path, "-q", temp_file],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                encoding='utf-8'
            )

            is_valid = result.returncode == 0
            error_msg = "" if is_valid else result.stderr.strip()

            return is_valid, error_msg

        except subprocess.TimeoutExpired:
            return False, "Timeout"
        except FileNotFoundError:
            return False, f"coqc not found: {self.coqc_path}"
        except Exception as e:
            return False, str(e)
        finally:
            if os.path.exists(temp_file):
                os.remove(temp_file)


class MetricsCalculator:


    @staticmethod
    def calculate_bleu(reference: str, hypothesis: str) -> float:

        if not NLTK_AVAILABLE:
            return -1.0


        ref_tokens = reference.split()
        hyp_tokens = hypothesis.split()

        if not hyp_tokens:
            return 0.0


        smoothing = SmoothingFunction().method1

        try:
            score = sentence_bleu([ref_tokens], hyp_tokens, smoothing_function=smoothing)
            return score
        except Exception as e:
            logging.warning(f"BLEU calculation failed: {e}")
            return -1.0

    @staticmethod
    def calculate_edit_distance(reference: str, hypothesis: str) -> int:

        if not LEVENSHTEIN_AVAILABLE:
            return -1

        try:
            return levenshtein_distance(reference, hypothesis)
        except Exception as e:
            logging.warning(f"Edit distance calculation failed: {e}")
            return -1

    @staticmethod
    def calculate_normalized_edit_distance(reference: str, hypothesis: str) -> float:

        if not LEVENSHTEIN_AVAILABLE:
            return -1.0

        dist = MetricsCalculator.calculate_edit_distance(reference, hypothesis)
        if dist == -1:
            return -1.0

        max_len = max(len(reference), len(hypothesis))
        if max_len == 0:
            return 0.0

        return dist / max_len

    @staticmethod
    def calculate_exact_match(reference: str, hypothesis: str) -> bool:

        return reference.strip() == hypothesis.strip()


@dataclass
class EvaluationResult:

    id: str
    function_name: str
    coq_valid: bool
    coq_error: str
    bleu_score: float
    edit_distance: int
    normalized_edit_distance: float
    exact_match: bool


class Evaluator:


    def __init__(self, config: EvaluationConfig):
        self.config = config
        self.verifier = CoqVerifier(config.coqc_path, config.coq_timeout)
        self.metrics = MetricsCalculator()

    def evaluate_single(self, prediction: Dict) -> EvaluationResult:


        example_id = prediction.get('id', '')
        function_name = prediction.get('function_name', '')
        implementation = prediction.get('implementation', '')
        specification = prediction.get('specification', '')
        ground_truth = prediction.get('ground_truth', '')
        generated_proof = prediction.get('generated_proof', '')


        coq_valid, coq_error = self.verifier.verify(
            implementation, specification, generated_proof
        )


        bleu_score = self.metrics.calculate_bleu(ground_truth, generated_proof)


        edit_dist = self.metrics.calculate_edit_distance(ground_truth, generated_proof)
        norm_edit_dist = self.metrics.calculate_normalized_edit_distance(ground_truth, generated_proof)


        exact_match = self.metrics.calculate_exact_match(ground_truth, generated_proof)

        return EvaluationResult(
            id=example_id,
            function_name=function_name,
            coq_valid=coq_valid,
            coq_error=coq_error,
            bleu_score=bleu_score,
            edit_distance=edit_dist,
            normalized_edit_distance=norm_edit_dist,
            exact_match=exact_match
        )

    def evaluate_all(self, predictions: List[Dict]) -> List[EvaluationResult]:

        results = []

        for prediction in tqdm(predictions, desc="Evaluating"):
            result = self.evaluate_single(prediction)
            results.append(result)

        return results

    def generate_report(self, results: List[EvaluationResult]) -> Dict:

        if not results:
            return {}


        total = len(results)
        coq_valid_count = sum(1 for r in results if r.coq_valid)
        exact_match_count = sum(1 for r in results if r.exact_match)


        bleu_scores = [r.bleu_score for r in results if r.bleu_score >= 0]
        avg_bleu = np.mean(bleu_scores) if bleu_scores else -1


        edit_distances = [r.edit_distance for r in results if r.edit_distance >= 0]
        avg_edit_dist = np.mean(edit_distances) if edit_distances else -1

        norm_edit_distances = [r.normalized_edit_distance for r in results if r.normalized_edit_distance >= 0]
        avg_norm_edit_dist = np.mean(norm_edit_distances) if norm_edit_distances else -1

        report = {
            "total_examples": total,
            "coq_compilation": {
                "valid_count": coq_valid_count,
                "valid_rate": coq_valid_count / total if total > 0 else 0,
                "invalid_count": total - coq_valid_count
            },
            "exact_match": {
                "count": exact_match_count,
                "rate": exact_match_count / total if total > 0 else 0
            },
            "bleu_score": {
                "average": float(avg_bleu),
                "min": float(min(bleu_scores)) if bleu_scores else -1,
                "max": float(max(bleu_scores)) if bleu_scores else -1,
                "std": float(np.std(bleu_scores)) if bleu_scores else -1
            },
            "edit_distance": {
                "average": float(avg_edit_dist),
                "normalized_average": float(avg_norm_edit_dist),
                "min": int(min(edit_distances)) if edit_distances else -1,
                "max": int(max(edit_distances)) if edit_distances else -1
            }
        }

        return report


def main():
    parser = argparse.ArgumentParser(
        description="Evaluate generated Coq proof sketches"
    )
    parser.add_argument(
        "--predictions",
        type=str,
        default="results/predictions.jsonl",
        help="Predictions file"
    )
    parser.add_argument(
        "--output",
        type=str,
        default="results/evaluation_report.json",
        help="Output report file"
    )
    parser.add_argument(
        "--coqc-path",
        type=str,
        default="coqc",
        help="Path to coqc compiler"
    )

    args = parser.parse_args()


    config = EvaluationConfig(
        predictions_file=args.predictions,
        output_file=args.output,
        coqc_path=args.coqc_path
    )

    setup_logging(config.log_file)

    logging.info("=" * 70)
    logging.info("EVALUATION STARTED")
    logging.info("=" * 70)


    if not os.path.exists(config.predictions_file):
        logging.error(f"Predictions file not found: {config.predictions_file}")
        return 1

    logging.info(f"Loading predictions from: {config.predictions_file}")
    predictions = []
    with open(config.predictions_file, 'r', encoding='utf-8') as f:
        for line in f:
            predictions.append(json.loads(line))

    logging.info(f"Loaded {len(predictions)} predictions")


    evaluator = Evaluator(config)
    results = evaluator.evaluate_all(predictions)


    report = evaluator.generate_report(results)


    output_dir = Path(config.output_file).parent
    output_dir.mkdir(parents=True, exist_ok=True)

    with open(config.output_file, 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2, ensure_ascii=False)


    detailed_file = output_dir / "detailed_results.jsonl"
    with open(detailed_file, 'w', encoding='utf-8') as f:
        for result in results:
            f.write(json.dumps(asdict(result), ensure_ascii=False) + '\n')


    logging.info("=" * 70)
    logging.info("EVALUATION REPORT")
    logging.info("=" * 70)
    logging.info(f"Total examples: {report['total_examples']}")
    logging.info(f"Coq compilation pass rate: {report['coq_compilation']['valid_rate']*100:.2f}%")
    logging.info(f"Exact match rate: {report['exact_match']['rate']*100:.2f}%")
    logging.info(f"Average BLEU score: {report['bleu_score']['average']:.4f}")
    logging.info(f"Average normalized edit distance: {report['edit_distance']['normalized_average']:.4f}")
    logging.info("=" * 70)

    logging.info(f"Full report saved to: {config.output_file}")
    logging.info(f"Detailed results saved to: {detailed_file}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
