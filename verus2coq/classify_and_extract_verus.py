#!/usr/bin/env python3


import json
import re
import logging
from pathlib import Path
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass
from enum import Enum


@dataclass
class ClassificationConfig:

    input_file: str = "data/sampled_5k.json"
    output_dir: str = "data"
    max_samples_per_category: int = 100
    log_file: str = "log/classification.log"


class RecursionType(Enum):

    NO_RECURSION = "no_recursion"
    STRUCTURAL = "structural_recursion"
    WELL_FOUNDED = "well_founded_recursion"
    MUTUAL = "mutual_recursion"


def setup_logging(log_file: str):

    Path(log_file).parent.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_file, mode='w', encoding='utf-8'),
            logging.StreamHandler()
        ]
    )


class VerusRecursionAnalyzer:


    @staticmethod
    def extract_verus_block(code: str) -> str:

        code = code.replace('\xa0', ' ')


        code = re.sub(r'^```rust\n', '', code.strip())
        code = re.sub(r'\n```$', '', code)


        pattern = r'verus!\s*\{'
        match = re.search(pattern, code)

        if not match:
            return code

        brace_start = match.end() - 1
        open_braces = 1
        brace_end = -1

        for i in range(brace_start + 1, len(code)):
            if code[i] == '{':
                open_braces += 1
            elif code[i] == '}':
                open_braces -= 1
                if open_braces == 0:
                    brace_end = i
                    break

        if brace_end != -1:
            return code[brace_start + 1:brace_end]

        return code

    @staticmethod
    def extract_functions(code: str) -> List[Dict[str, str]]:

        functions = []


        func_pattern = r'(?:pub\s+)?(?:spec\s+|exec\s+)?fn\s+([a-zA-Z0-9_]+)\s*(?:<[^>]*>)?\s*\([^)]*\)'

        for match in re.finditer(func_pattern, code):
            func_name = match.group(1)
            func_start = match.start()


            body_start = code.find('{', func_start)
            if body_start == -1:
                continue


            open_braces = 1
            body_end = -1
            for i in range(body_start + 1, len(code)):
                if code[i] == '{':
                    open_braces += 1
                elif code[i] == '}':
                    open_braces -= 1
                    if open_braces == 0:
                        body_end = i
                        break

            if body_end != -1:
                func_code = code[func_start:body_end + 1]
                functions.append({
                    'name': func_name,
                    'code': func_code
                })

        return functions

    @staticmethod
    def has_recursive_call(func_name: str, func_code: str) -> bool:


        call_pattern = rf'\b{re.escape(func_name)}\s*\('


        func_def_pattern = rf'fn\s+{re.escape(func_name)}\s*(?:<[^>]*>)?\s*\('


        code_without_def = re.sub(func_def_pattern, '', func_code, count=1)


        return bool(re.search(call_pattern, code_without_def))

    @staticmethod
    def analyze_decreases_clause(func_code: str) -> Optional[str]:


        decreases_pattern = r'decreases\s+([^,\n{]+(?:,\s*[^,\n{]+)*)'

        match = re.search(decreases_pattern, func_code)
        if match:
            return match.group(1).strip()
        return None

    @staticmethod
    def is_structural_recursion(decreases_clause: str, func_code: str) -> bool:

        if not decreases_clause:
            return False


        structural_patterns = [
            r'^\w+$',
            r'^\w+\s*-\s*\w+$',
            r'^length\s*\([^)]+\)$',
            r'^size\s*\([^)]+\)$',
            r'^\w+\.len\(\)$',
        ]

        for pattern in structural_patterns:
            if re.match(pattern, decreases_clause.strip()):
                return True

        return False

    @staticmethod
    def is_well_founded_recursion(decreases_clause: str, func_code: str) -> bool:

        if not decreases_clause:
            return False


        well_founded_patterns = [
            r'\([^)]+,\s*[^)]+\)',
            r'\w+\s*\([^)]+\)',
        ]

        for pattern in well_founded_patterns:
            if re.search(pattern, decreases_clause):
                return True

        return False

    @classmethod
    def classify_recursion(cls, code: str) -> RecursionType:

        verus_block = cls.extract_verus_block(code)
        functions = cls.extract_functions(verus_block)

        if not functions:
            return RecursionType.NO_RECURSION


        func_names = [f['name'] for f in functions]
        if len(func_names) > 1:

            for i, func1 in enumerate(functions):
                for j, func2 in enumerate(functions):
                    if i != j:

                        call_pattern = rf'\b{re.escape(func2["name"])}\s*\('
                        if re.search(call_pattern, func1['code']):

                            return RecursionType.MUTUAL


        has_recursion = False
        recursion_types = []

        for func in functions:
            if cls.has_recursive_call(func['name'], func['code']):
                has_recursion = True


                decreases = cls.analyze_decreases_clause(func['code'])

                if decreases:
                    if cls.is_structural_recursion(decreases, func['code']):
                        recursion_types.append(RecursionType.STRUCTURAL)
                    elif cls.is_well_founded_recursion(decreases, func['code']):
                        recursion_types.append(RecursionType.WELL_FOUNDED)
                    else:

                        recursion_types.append(RecursionType.STRUCTURAL)

        if not has_recursion:
            return RecursionType.NO_RECURSION


        if RecursionType.WELL_FOUNDED in recursion_types:
            return RecursionType.WELL_FOUNDED
        elif RecursionType.STRUCTURAL in recursion_types:
            return RecursionType.STRUCTURAL
        else:

            return RecursionType.STRUCTURAL


class VerusDataExtractor:


    def __init__(self, config: ClassificationConfig):
        self.config = config
        self.analyzer = VerusRecursionAnalyzer()
        self.categories = {
            RecursionType.NO_RECURSION: [],
            RecursionType.STRUCTURAL: [],
            RecursionType.WELL_FOUNDED: [],
            RecursionType.MUTUAL: []
        }

    def load_data(self) -> List[Dict]:

        logging.info(f"Loading data from {self.config.input_file}")

        try:
            with open(self.config.input_file, 'r', encoding='utf-8') as f:
                data = json.load(f)

            logging.info(f"Loaded {len(data)} samples")
            return data

        except FileNotFoundError:
            logging.error(f"File not found: {self.config.input_file}")
            return []
        except json.JSONDecodeError as e:
            logging.error(f"Failed to parse JSON: {e}")
            return []

    def classify_and_extract(self, data: List[Dict]):

        logging.info("Starting classification...")

        for idx, item in enumerate(data):
            if idx % 100 == 0:
                logging.info(f"Processed {idx}/{len(data)} samples")


            verus_code = item.get('output', '')
            if not verus_code:
                continue


            try:
                recursion_type = self.analyzer.classify_recursion(verus_code)


                if len(self.categories[recursion_type]) < self.config.max_samples_per_category:
                    self.categories[recursion_type].append(item)

            except Exception as e:
                logging.warning(f"Failed to classify sample {idx}: {e}")
                continue


            if all(len(samples) >= self.config.max_samples_per_category
                   for samples in self.categories.values()):
                logging.info("All categories full, stopping early")
                break


        logging.info("\nClassification Statistics:")
        for recursion_type, samples in self.categories.items():
            logging.info(f"  {recursion_type.value}: {len(samples)} samples")

    def save_categories(self):

        output_dir = Path(self.config.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        logging.info("\nSaving categorized data...")

        for recursion_type, samples in self.categories.items():
            if not samples:
                logging.warning(f"No samples for {recursion_type.value}, skipping")
                continue

            output_file = output_dir / f"verus_{recursion_type.value}.json"

            try:
                with open(output_file, 'w', encoding='utf-8') as f:
                    json.dump(samples, f, indent=2, ensure_ascii=False)

                logging.info(f"Saved {len(samples)} samples to {output_file}")

            except Exception as e:
                logging.error(f"Failed to save {output_file}: {e}")

    def generate_report(self):

        print("\n" + "=" * 70)
        print("VERUS CODE CLASSIFICATION REPORT")
        print("=" * 70)

        total_samples = sum(len(samples) for samples in self.categories.values())
        print(f"Total Samples Extracted: {total_samples}")
        print("-" * 70)

        for recursion_type, samples in self.categories.items():
            count = len(samples)
            percentage = (count / total_samples * 100) if total_samples > 0 else 0
            print(f"{recursion_type.value:30s}: {count:4d} ({percentage:5.2f}%)")

        print("=" * 70)


        print("\nExample from each category:")
        print("-" * 70)

        for recursion_type, samples in self.categories.items():
            if samples:
                example = samples[0]
                verus_code = example.get('output', '')[:200]
                print(f"\n{recursion_type.value}:")
                print(f"  ID: {example.get('id', 'N/A')}")
                print(f"  Code preview: {verus_code}...")

        print("\n" + "=" * 70)


def main():

    config = ClassificationConfig()


    setup_logging(config.log_file)

    logging.info("=" * 70)
    logging.info("VERUS CODE CLASSIFICATION AND EXTRACTION")
    logging.info("=" * 70)


    extractor = VerusDataExtractor(config)


    data = extractor.load_data()
    if not data:
        logging.error("No data loaded, exiting")
        return


    extractor.classify_and_extract(data)


    extractor.save_categories()


    extractor.generate_report()

    logging.info("\nClassification complete!")


if __name__ == "__main__":
    main()
