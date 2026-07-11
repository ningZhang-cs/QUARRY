#!/usr/bin/env python3


import os
import sys
import json
import random
import argparse
import logging
from pathlib import Path
from typing import List, Dict, Tuple
from dataclasses import dataclass
from tqdm import tqdm


@dataclass
class DatasetConfig:

    input_file: str = "data/raw/extracted_data.jsonl"
    output_dir: str = "data/processed"
    train_ratio: float = 0.8
    val_ratio: float = 0.1
    test_ratio: float = 0.1
    random_seed: int = 42
    shuffle: bool = True
    log_file: str = "logs/dataset_preparation.log"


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


class DatasetPreparer:


    INSTRUCTION_TEMPLATE = (
        "Given the following Coq function implementation and specification, "
        "generate a complete proof sketch that proves the specification holds for the implementation."
    )

    def __init__(self, config: DatasetConfig):
        self.config = config
        random.seed(config.random_seed)

    def load_raw_data(self) -> List[Dict]:

        if not os.path.exists(self.config.input_file):
            raise FileNotFoundError(f"Input file not found: {self.config.input_file}")

        logging.info(f"Loading data from: {self.config.input_file}")

        examples = []
        with open(self.config.input_file, 'r', encoding='utf-8') as f:
            for line in f:
                examples.append(json.loads(line))

        logging.info(f"Loaded {len(examples)} examples")
        return examples

    def convert_to_llama_factory_format(self, example: Dict) -> Dict:


        input_text = f"""Implementation:
```coq
{example['coq_implementation']}
```

Specification:
```coq
{example['coq_specification']}
```"""


        output_text = example['coq_proof_sketch']

        return {
            "instruction": self.INSTRUCTION_TEMPLATE,
            "input": input_text,
            "output": output_text,

            "metadata": {
                "id": example['id'],
                "function_name": example.get('verus_function_name', ''),
                "impl_length": example.get('impl_length', 0),
                "spec_length": example.get('spec_length', 0),
                "proof_length": example.get('proof_length', 0)
            }
        }

    def split_dataset(self, examples: List[Dict]) -> Tuple[List[Dict], List[Dict], List[Dict]]:

        if self.config.shuffle:
            random.shuffle(examples)

        total = len(examples)
        train_size = int(total * self.config.train_ratio)
        val_size = int(total * self.config.val_ratio)

        train_data = examples[:train_size]
        val_data = examples[train_size:train_size + val_size]
        test_data = examples[train_size + val_size:]

        logging.info(f"Dataset split:")
        logging.info(f"  Training: {len(train_data)} ({len(train_data)/total*100:.1f}%)")
        logging.info(f"  Validation: {len(val_data)} ({len(val_data)/total*100:.1f}%)")
        logging.info(f"  Test: {len(test_data)} ({len(test_data)/total*100:.1f}%)")

        return train_data, val_data, test_data

    def save_dataset(self, data: List[Dict], filename: str):

        output_dir = Path(self.config.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        output_file = output_dir / filename

        logging.info(f"Saving {len(data)} examples to {output_file}")

        with open(output_file, 'w', encoding='utf-8') as f:
            for example in data:
                f.write(json.dumps(example, ensure_ascii=False) + '\n')

    def generate_dataset_info(self, train_data: List[Dict], val_data: List[Dict], test_data: List[Dict]):

        dataset_info = {
            "coq_proof_generation": {
                "file_name": "processed",
                "formatting": "alpaca",
                "columns": {
                    "prompt": "instruction",
                    "query": "input",
                    "response": "output"
                },
                "tags": {
                    "role_tag": "instruction",
                    "content_tag": "input",
                    "user_tag": "",
                    "assistant_tag": ""
                }
            }
        }

        output_file = Path(self.config.output_dir) / "dataset_info.json"

        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(dataset_info, f, indent=2, ensure_ascii=False)

        logging.info(f"Dataset info saved to {output_file}")

    def prepare(self):


        raw_examples = self.load_raw_data()


        logging.info("Converting to LLaMA-Factory format...")
        converted_examples = []
        for example in tqdm(raw_examples, desc="Converting"):
            converted = self.convert_to_llama_factory_format(example)
            converted_examples.append(converted)


        train_data, val_data, test_data = self.split_dataset(converted_examples)


        self.save_dataset(train_data, "train.jsonl")
        self.save_dataset(val_data, "val.jsonl")
        self.save_dataset(test_data, "test.jsonl")


        self.generate_dataset_info(train_data, val_data, test_data)


        self.generate_statistics(train_data, val_data, test_data)

    def generate_statistics(self, train_data: List[Dict], val_data: List[Dict], test_data: List[Dict]):

        def calc_stats(data: List[Dict], split_name: str):
            if not data:
                return {}

            input_lengths = [len(d['input']) for d in data]
            output_lengths = [len(d['output']) for d in data]

            return {
                "split": split_name,
                "count": len(data),
                "avg_input_length": sum(input_lengths) / len(input_lengths),
                "avg_output_length": sum(output_lengths) / len(output_lengths),
                "max_input_length": max(input_lengths),
                "max_output_length": max(output_lengths),
                "min_input_length": min(input_lengths),
                "min_output_length": min(output_lengths)
            }

        stats = {
            "train": calc_stats(train_data, "train"),
            "val": calc_stats(val_data, "val"),
            "test": calc_stats(test_data, "test"),
            "total": len(train_data) + len(val_data) + len(test_data)
        }

        output_file = Path(self.config.output_dir) / "statistics.json"

        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(stats, f, indent=2, ensure_ascii=False)

        logging.info("Dataset statistics:")
        for split_name in ["train", "val", "test"]:
            split_stats = stats[split_name]
            logging.info(f"  {split_name.upper()}:")
            logging.info(f"    Count: {split_stats['count']}")
            logging.info(f"    Avg input length: {split_stats['avg_input_length']:.1f} chars")
            logging.info(f"    Avg output length: {split_stats['avg_output_length']:.1f} chars")


def main():
    parser = argparse.ArgumentParser(
        description="Prepare dataset for LLaMA-Factory fine-tuning"
    )
    parser.add_argument(
        "--input-file",
        type=str,
        default="data/raw/extracted_data.jsonl",
        help="Input file with extracted data"
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="data/processed",
        help="Output directory for processed datasets"
    )
    parser.add_argument(
        "--train-ratio",
        type=float,
        default=0.8,
        help="Training set ratio"
    )
    parser.add_argument(
        "--val-ratio",
        type=float,
        default=0.1,
        help="Validation set ratio"
    )
    parser.add_argument(
        "--test-ratio",
        type=float,
        default=0.1,
        help="Test set ratio"
    )
    parser.add_argument(
        "--random-seed",
        type=int,
        default=42,
        help="Random seed for shuffling"
    )
    parser.add_argument(
        "--no-shuffle",
        action="store_true",
        help="Don't shuffle data before splitting"
    )

    args = parser.parse_args()


    total_ratio = args.train_ratio + args.val_ratio + args.test_ratio
    if abs(total_ratio - 1.0) > 0.01:
        print(f"Error: Ratios must sum to 1.0 (got {total_ratio})")
        return 1


    config = DatasetConfig(
        input_file=args.input_file,
        output_dir=args.output_dir,
        train_ratio=args.train_ratio,
        val_ratio=args.val_ratio,
        test_ratio=args.test_ratio,
        random_seed=args.random_seed,
        shuffle=not args.no_shuffle
    )

    setup_logging(config.log_file)

    logging.info("=" * 70)
    logging.info("DATASET PREPARATION STARTED")
    logging.info("=" * 70)


    preparer = DatasetPreparer(config)

    try:
        preparer.prepare()

        logging.info("=" * 70)
        logging.info("DATASET PREPARATION COMPLETED SUCCESSFULLY")
        logging.info("=" * 70)

        return 0

    except Exception as e:
        logging.error(f"Dataset preparation failed: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
