#!/usr/bin/env python3


import os
import sys
import json
import sqlite3
import argparse
import logging
from pathlib import Path
from typing import List, Dict
from dataclasses import dataclass, asdict
from tqdm import tqdm


@dataclass
class ExtractionConfig:

    db_path: str = "../data/verus_to_coq_pipeline.db"
    output_dir: str = "data/raw"
    min_impl_length: int = 50
    min_spec_length: int = 20
    min_proof_length: int = 30
    log_file: str = "logs/extraction.log"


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


@dataclass
class CoqTrainingExample:

    id: str
    coq_implementation: str
    coq_specification: str
    coq_proof_sketch: str
    verus_function_name: str = ""


    impl_length: int = 0
    spec_length: int = 0
    proof_length: int = 0


class DataExtractor:


    def __init__(self, config: ExtractionConfig):
        self.config = config
        self.examples: List[CoqTrainingExample] = []

    def extract_from_database(self) -> List[CoqTrainingExample]:

        if not os.path.exists(self.config.db_path):
            raise FileNotFoundError(f"Database not found: {self.config.db_path}")

        logging.info(f"Connecting to database: {self.config.db_path}")

        conn = sqlite3.connect(self.config.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()


        cursor.execute("""
            SELECT 
                id,
                verus_function_name,
                coq_implementation,
                coq_specification,
                coq_proof_sketch
            FROM translations
            WHERE status = 'success'
                AND coq_implementation IS NOT NULL
                AND coq_specification IS NOT NULL
                AND coq_proof_sketch IS NOT NULL
                AND LENGTH(coq_implementation) > ?
                AND LENGTH(coq_specification) > ?
                AND LENGTH(coq_proof_sketch) > ?
        """, (
            self.config.min_impl_length,
            self.config.min_spec_length,
            self.config.min_proof_length
        ))

        records = cursor.fetchall()
        conn.close()

        logging.info(f"Found {len(records)} successful translation records")


        examples = []
        for record in tqdm(records, desc="Processing records"):
            example = CoqTrainingExample(
                id=record['id'],
                verus_function_name=record['verus_function_name'] or "",
                coq_implementation=record['coq_implementation'].strip(),
                coq_specification=record['coq_specification'].strip(),
                coq_proof_sketch=record['coq_proof_sketch'].strip(),
                impl_length=len(record['coq_implementation']),
                spec_length=len(record['coq_specification']),
                proof_length=len(record['coq_proof_sketch'])
            )
            examples.append(example)

        self.examples = examples
        return examples

    def save_raw_data(self):

        output_dir = Path(self.config.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        output_file = output_dir / "extracted_data.jsonl"

        logging.info(f"Saving {len(self.examples)} examples to {output_file}")

        with open(output_file, 'w', encoding='utf-8') as f:
            for example in self.examples:
                f.write(json.dumps(asdict(example), ensure_ascii=False) + '\n')

        logging.info(f"Data saved successfully")

    def generate_statistics(self):

        if not self.examples:
            logging.warning("No examples to generate statistics")
            return

        stats = {
            "total_examples": len(self.examples),
            "avg_impl_length": sum(e.impl_length for e in self.examples) / len(self.examples),
            "avg_spec_length": sum(e.spec_length for e in self.examples) / len(self.examples),
            "avg_proof_length": sum(e.proof_length for e in self.examples) / len(self.examples),
            "min_impl_length": min(e.impl_length for e in self.examples),
            "max_impl_length": max(e.impl_length for e in self.examples),
            "min_spec_length": min(e.spec_length for e in self.examples),
            "max_spec_length": max(e.spec_length for e in self.examples),
            "min_proof_length": min(e.proof_length for e in self.examples),
            "max_proof_length": max(e.proof_length for e in self.examples),
        }

        output_dir = Path(self.config.output_dir)
        stats_file = output_dir / "statistics.json"

        with open(stats_file, 'w', encoding='utf-8') as f:
            json.dump(stats, f, indent=2, ensure_ascii=False)

        logging.info("Statistics:")
        logging.info(f"  Total examples: {stats['total_examples']}")
        logging.info(f"  Avg implementation length: {stats['avg_impl_length']:.1f} chars")
        logging.info(f"  Avg specification length: {stats['avg_spec_length']:.1f} chars")
        logging.info(f"  Avg proof length: {stats['avg_proof_length']:.1f} chars")

        return stats


def main():
    parser = argparse.ArgumentParser(
        description="Extract successful translation data from pipeline database"
    )
    parser.add_argument(
        "--db-path",
        type=str,
        default="../data/verus_to_coq_pipeline.db",
        help="Path to the pipeline database"
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="data/raw",
        help="Output directory for extracted data"
    )
    parser.add_argument(
        "--min-impl-length",
        type=int,
        default=50,
        help="Minimum implementation length (characters)"
    )
    parser.add_argument(
        "--min-spec-length",
        type=int,
        default=20,
        help="Minimum specification length (characters)"
    )
    parser.add_argument(
        "--min-proof-length",
        type=int,
        default=30,
        help="Minimum proof length (characters)"
    )

    args = parser.parse_args()


    config = ExtractionConfig(
        db_path=args.db_path,
        output_dir=args.output_dir,
        min_impl_length=args.min_impl_length,
        min_spec_length=args.min_spec_length,
        min_proof_length=args.min_proof_length
    )

    setup_logging(config.log_file)

    logging.info("=" * 70)
    logging.info("DATA EXTRACTION STARTED")
    logging.info("=" * 70)


    extractor = DataExtractor(config)

    try:
        examples = extractor.extract_from_database()

        if not examples:
            logging.error("No examples extracted. Check database and filters.")
            return 1


        extractor.save_raw_data()


        extractor.generate_statistics()

        logging.info("=" * 70)
        logging.info("DATA EXTRACTION COMPLETED SUCCESSFULLY")
        logging.info("=" * 70)

        return 0

    except Exception as e:
        logging.error(f"Extraction failed: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
