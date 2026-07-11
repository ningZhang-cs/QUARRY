#!/usr/bin/env python3


import os
import sys
import json
import argparse
import logging
from pathlib import Path
from typing import List, Dict
from dataclasses import dataclass
from tqdm import tqdm


try:
    from llamafactory.chat import ChatModel
    from llamafactory.extras.misc import torch_gc
except ImportError:
    print("Error: LLaMA-Factory not installed")
    print("Please install: pip install llamafactory")
    sys.exit(1)


@dataclass
class InferenceConfig:

    model_path: str = "models/checkpoints/lora_qwen2.5_7b"
    adapter_path: str = None
    test_file: str = "data/processed/test.jsonl"
    output_file: str = "results/predictions.jsonl"
    batch_size: int = 1
    max_new_tokens: int = 2048
    temperature: float = 0.7
    top_p: float = 0.9
    top_k: int = 50
    do_sample: bool = True
    log_file: str = "logs/inference.log"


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


class CoqProofGenerator:


    def __init__(self, config: InferenceConfig):
        self.config = config
        self.model = None
        self._load_model()

    def _load_model(self):

        logging.info(f"Loading model from: {self.config.model_path}")


        args = {
            "model_name_or_path": self.config.model_path,
            "template": "default",
            "finetuning_type": "lora" if self.config.adapter_path else "full",
        }

        if self.config.adapter_path:
            args["adapter_name_or_path"] = self.config.adapter_path

        try:
            self.model = ChatModel(args)
            logging.info("Model loaded successfully")
        except Exception as e:
            logging.error(f"Failed to load model: {e}")
            raise

    def generate_proof(self, implementation: str, specification: str) -> str:


        input_text = f"""Implementation:
```coq
{implementation}
```

Specification:
```coq
{specification}
```"""


        messages = [
            {
                "role": "user",
                "content": (
                    "Given the following Coq function implementation and specification, "
                    "generate a complete proof sketch that proves the specification holds for the implementation.\n\n"
                    + input_text
                )
            }
        ]


        try:
            response = self.model.chat(
                messages,
                max_new_tokens=self.config.max_new_tokens,
                temperature=self.config.temperature,
                top_p=self.config.top_p,
                top_k=self.config.top_k,
                do_sample=self.config.do_sample
            )


            if isinstance(response, list) and len(response) > 0:
                return response[0].response_text
            elif hasattr(response, 'response_text'):
                return response.response_text
            else:
                return str(response)

        except Exception as e:
            logging.error(f"Generation failed: {e}")
            return ""

    def batch_generate(self, test_examples: List[Dict]) -> List[Dict]:

        results = []

        for example in tqdm(test_examples, desc="Generating proofs"):

            metadata = example.get('metadata', {})


            input_text = example.get('input', '')


            impl_start = input_text.find("Implementation:\n```coq\n")
            impl_end = input_text.find("```\n\nSpecification:")
            spec_start = input_text.find("Specification:\n```coq\n")
            spec_end = input_text.rfind("```")

            if impl_start != -1 and impl_end != -1:
                implementation = input_text[impl_start + len("Implementation:\n```coq\n"):impl_end]
            else:
                implementation = ""

            if spec_start != -1 and spec_end != -1:
                specification = input_text[spec_start + len("Specification:\n```coq\n"):spec_end]
            else:
                specification = ""


            generated_proof = self.generate_proof(implementation, specification)


            result = {
                "id": metadata.get('id', ''),
                "function_name": metadata.get('function_name', ''),
                "implementation": implementation,
                "specification": specification,
                "ground_truth": example.get('output', ''),
                "generated_proof": generated_proof
            }

            results.append(result)


            if len(results) % 10 == 0:
                torch_gc()

        return results


def main():
    parser = argparse.ArgumentParser(
        description="Generate Coq proof sketches using fine-tuned model"
    )
    parser.add_argument(
        "--model-path",
        type=str,
        required=True,
        help="Path to the fine-tuned model"
    )
    parser.add_argument(
        "--adapter-path",
        type=str,
        default=None,
        help="Path to LoRA adapter (if using LoRA)"
    )
    parser.add_argument(
        "--test-file",
        type=str,
        default="data/processed/test.jsonl",
        help="Test data file"
    )
    parser.add_argument(
        "--output-file",
        type=str,
        default="results/predictions.jsonl",
        help="Output file for predictions"
    )
    parser.add_argument(
        "--max-new-tokens",
        type=int,
        default=2048,
        help="Maximum number of tokens to generate"
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.7,
        help="Sampling temperature"
    )
    parser.add_argument(
        "--top-p",
        type=float,
        default=0.9,
        help="Nucleus sampling top-p"
    )

    args = parser.parse_args()


    config = InferenceConfig(
        model_path=args.model_path,
        adapter_path=args.adapter_path,
        test_file=args.test_file,
        output_file=args.output_file,
        max_new_tokens=args.max_new_tokens,
        temperature=args.temperature,
        top_p=args.top_p
    )

    setup_logging(config.log_file)

    logging.info("=" * 70)
    logging.info("INFERENCE STARTED")
    logging.info("=" * 70)


    if not os.path.exists(config.test_file):
        logging.error(f"Test file not found: {config.test_file}")
        return 1

    logging.info(f"Loading test data from: {config.test_file}")
    test_examples = []
    with open(config.test_file, 'r', encoding='utf-8') as f:
        for line in f:
            test_examples.append(json.loads(line))

    logging.info(f"Loaded {len(test_examples)} test examples")


    generator = CoqProofGenerator(config)


    results = generator.batch_generate(test_examples)


    output_dir = Path(config.output_file).parent
    output_dir.mkdir(parents=True, exist_ok=True)

    logging.info(f"Saving results to: {config.output_file}")
    with open(config.output_file, 'w', encoding='utf-8') as f:
        for result in results:
            f.write(json.dumps(result, ensure_ascii=False) + '\n')

    logging.info("=" * 70)
    logging.info("INFERENCE COMPLETED SUCCESSFULLY")
    logging.info("=" * 70)

    return 0


if __name__ == "__main__":
    sys.exit(main())
