#!/usr/bin/env python3


import os
import re
import json
import time
import shutil
import sqlite3
import tempfile
import argparse
import subprocess
import logging
from pathlib import Path
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass, asdict, field
from enum import Enum
import concurrent.futures
from functools import partial
import pandas as pd
from tqdm import tqdm
from openai.types.chat import (
    ChatCompletionSystemMessageParam as SystemMessage,
    ChatCompletionUserMessageParam as UserMessage,
    ChatCompletionMessageParam as Message,
    ChatCompletionMessage as Response,
)


try:
    from litellm import completion
    from litellm.exceptions import UnsupportedParamsError, BadRequestError
    LITELLM_AVAILABLE = True
except ImportError:
    LITELLM_AVAILABLE = False
    logging.warning("LiteLLM not available, falling back to OpenAI client")


@dataclass
class PipelineConfig:


    input_file: str = "data/sampled_5k.json"
    output_database_file: str = "data/verus_to_coq_pipeline.db"
    prompt_directory: Path = Path("./prompts_pipeline")
    log_file: str = "log/pipeline.log"


    model: str = "deepseek/deepseek-v3-1-terminus"

    base_url: str = "https://ark.cn-beijing.volces.com/api/v3"

    api_key: str = os.getenv("DEEPSEEK_API_KEY", "")
    temperature: float = 1.0
    top_p: float = 0.95


    use_litellm: bool = True

    unsupported_params = ["n"]


    coqc_path: str = "coqc"
    coq_timeout: int = 60


    max_workers: int = 1
    api_retry_attempts: int = 3
    api_retry_delay: int = 2


    num_rollouts_stage1: int = 8
    num_rollouts_stage2: int = 8
    num_rollouts_stage3: int = 8


    validation_workers: int = 8


    selection_strategy: str = "first_valid"


class TranslationStatus(Enum):

    PENDING = "pending"
    STAGE1_FAILED = "stage1_failed"
    STAGE2_FAILED = "stage2_failed"
    STAGE3_FAILED = "stage3_failed"
    SUCCESS = "success"
    PARSING_FAILED = "parsing_failed"


@dataclass
class VerusProofStructure:

    invariants: List[Dict[str, str]]
    asserts: List[Dict[str, str]]
    loop_contexts: List[Dict[str, str]]


@dataclass
class VerusFunction:

    name: str
    signature: str
    implementation: str
    spec: str
    proof_structure: VerusProofStructure
    spec_functions: str


@dataclass
class CoqTranslation:

    implementation: str
    specification: str
    proof_sketch: str
    theorem_name: str


@dataclass
class TranslationRecord:

    id: str
    verus_code: str
    status: str

    verus_function_name: str = ""
    verus_signature: str = ""
    verus_impl: str = ""
    verus_spec: str = ""
    verus_invariants: str = ""
    verus_asserts: str = ""

    coq_implementation: str = ""
    coq_specification: str = ""
    coq_proof_sketch: str = ""

    prompt_stage1: str = ""
    prompt_stage2: str = ""
    prompt_stage3: str = ""


    num_rollouts_stage1: int = 0
    num_rollouts_stage2: int = 0
    num_rollouts_stage3: int = 0
    selected_rollout_stage1: int = -1
    selected_rollout_stage2: int = -1
    selected_rollout_stage3: int = -1

    error_message: str = ""
    failed_stage: str = ""
    failed_raw_output: str = ""


def setup_logging(log_file: str):

    logger = logging.getLogger()
    logger.setLevel(logging.INFO)

    if logger.hasHandlers():
        logger.handlers.clear()

    file_handler = logging.FileHandler(log_file, mode='a', encoding='utf-8')
    file_handler.setLevel(logging.INFO)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.WARNING)

    formatter = logging.Formatter(
        '%(asctime)s - [%(processName)s] - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    logging.info(f"Logging initialized. Log file: {log_file}")


class TranslationDatabase:


    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_schema()

    def _init_schema(self):

        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute('''
            CREATE TABLE IF NOT EXISTS translations (
                id TEXT PRIMARY KEY,
                verus_code TEXT,
                status TEXT,
                
                verus_function_name TEXT,
                verus_signature TEXT,
                verus_impl TEXT,
                verus_spec TEXT,
                verus_invariants TEXT,
                verus_asserts TEXT,
                
                coq_implementation TEXT,
                coq_specification TEXT,
                coq_proof_sketch TEXT,
                
                prompt_stage1 TEXT,
                prompt_stage2 TEXT,
                prompt_stage3 TEXT,
                
                num_rollouts_stage1 INTEGER,
                num_rollouts_stage2 INTEGER,
                num_rollouts_stage3 INTEGER,
                selected_rollout_stage1 INTEGER,
                selected_rollout_stage2 INTEGER,
                selected_rollout_stage3 INTEGER,
                
                error_message TEXT,
                failed_stage TEXT,
                failed_raw_output TEXT,
                
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            ''')
            conn.commit()
            conn.close()
            logging.info(f"Database initialized: {self.db_path}")
        except sqlite3.Error as e:
            logging.error(f"Database initialization failed: {e}")
            raise

    def save_record(self, record: TranslationRecord):

        try:
            conn = sqlite3.connect(self.db_path, timeout=10)
            cursor = conn.cursor()

            record_dict = asdict(record)
            columns = ', '.join(record_dict.keys())
            placeholders = ', '.join(['?' for _ in record_dict])

            cursor.execute(f'''
            INSERT OR REPLACE INTO translations ({columns})
            VALUES ({placeholders})
            ''', tuple(record_dict.values()))

            conn.commit()
            conn.close()
        except sqlite3.Error as e:
            logging.error(f"Failed to save record {record.id}: {e}")

    def get_processed_ids(self) -> set:

        if not os.path.exists(self.db_path):
            return set()

        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM translations")
            ids = {row[0] for row in cursor.fetchall()}
            conn.close()
            return ids
        except sqlite3.Error:
            return set()

    def get_statistics(self) -> Dict:

        try:
            conn = sqlite3.connect(self.db_path)
            df = pd.read_sql_query(
                "SELECT status, COUNT(*) as count FROM translations GROUP BY status",
                conn
            )
            conn.close()
            return df.to_dict('records')
        except Exception as e:
            logging.error(f"Failed to get statistics: {e}")
            return []


class VerusParser:


    @staticmethod
    def extract_verus_block(verus_code: str) -> str:

        verus_code = verus_code.replace('\xa0', ' ')


        try:

            pattern = r'verus!\s*\{'
            match = re.search(pattern, verus_code)

            if not match:

                return verus_code


            brace_start = match.end() - 1

            open_braces = 1
            brace_end = -1
            for i in range(brace_start + 1, len(verus_code)):
                if verus_code[i] == '{':
                    open_braces += 1
                elif verus_code[i] == '}':
                    open_braces -= 1
                    if open_braces == 0:
                        brace_end = i
                        break

            if brace_end != -1:
                return verus_code[brace_start + 1:brace_end]
        except (ValueError, AttributeError) as e:
            logging.warning(f"Failed to extract verus block: {e}")
            pass

        return verus_code

    @staticmethod
    def extract_invariants(implementation: str) -> List[Dict[str, str]]:

        invariants = []


        pattern = r'invariant\s+((?:(?!(?:decreases|ensures|requires|while|for|\{)).)+)'
        matches = re.finditer(pattern, implementation, re.DOTALL)

        for idx, match in enumerate(matches):
            invariant_text = match.group(1).strip()
            start = max(0, match.start() - 50)
            end = min(len(implementation), match.end() + 50)
            context = implementation[start:end]

            invariants.append({
                "text": invariant_text,
                "location": f"invariant_{idx}",
                "context": context,
                "position": match.start()
            })

        return invariants

    @staticmethod
    def extract_asserts(implementation: str) -> List[Dict[str, str]]:

        asserts = []
        pattern = r'assert\s*\(([^)]+)\)'
        matches = re.finditer(pattern, implementation, re.DOTALL)

        for idx, match in enumerate(matches):
            assert_text = match.group(1).strip()
            start = max(0, match.start() - 50)
            end = min(len(implementation), match.end() + 50)
            context = implementation[start:end]

            asserts.append({
                "text": assert_text,
                "location": f"assert_{idx}",
                "context": context,
                "position": match.start()
            })

        return asserts

    @staticmethod
    def remove_proof_blocks(implementation: str) -> str:


        result = implementation

        while True:

            match = re.search(r'proof\s*\{', result)
            if not match:
                break


            brace_start = match.end() - 1
            open_braces = 1
            brace_end = -1

            for i in range(brace_start + 1, len(result)):
                if result[i] == '{':
                    open_braces += 1
                elif result[i] == '}':
                    open_braces -= 1
                    if open_braces == 0:
                        brace_end = i
                        break

            if brace_end != -1:

                result = result[:match.start()] + result[brace_end + 1:]
            else:

                break

        return result


    @staticmethod
    def identify_loop_contexts(implementation: str) -> List[Dict[str, str]]:

        loops = []

        while_pattern = r'while\s+([^{]+)\{'
        for idx, match in enumerate(re.finditer(while_pattern, implementation)):
            loops.append({
                "type": "while",
                "condition": match.group(1).strip(),
                "location": f"while_loop_{idx}",
                "position": match.start()
            })

        for_pattern = r'for\s+([^{]+)\{'
        for idx, match in enumerate(re.finditer(for_pattern, implementation)):
            loops.append({
                "type": "for",
                "header": match.group(1).strip(),
                "location": f"for_loop_{idx}",
                "position": match.start()
            })

        return loops

    @classmethod
    def parse_function(cls, verus_code: str, function_index: int = 0) -> Optional[VerusFunction]:

        content = cls.extract_verus_block(verus_code)

        if not content.strip():
            logging.warning("Empty Verus content after extraction")
            return None


        spec_functions = []
        spec_pattern = r'(?:pub\s+)?spec\s+fn\s+([a-zA-Z0-9_]+)'

        current_pos = 0
        while current_pos < len(content):
            spec_match = re.search(spec_pattern, content[current_pos:])
            if not spec_match:
                break

            spec_start = current_pos + spec_match.start()
            try:

                body_start_rel = content[spec_start:].index('{')
                body_start_abs = spec_start + body_start_rel


                open_braces = 1
                body_end_abs = -1
                for i in range(body_start_abs + 1, len(content)):
                    if content[i] == '{':
                        open_braces += 1
                    elif content[i] == '}':
                        open_braces -= 1
                        if open_braces == 0:
                            body_end_abs = i + 1
                            break

                if body_end_abs != -1:
                    spec_func_code = content[spec_start:body_end_abs]
                    spec_functions.append(spec_func_code)
                    current_pos = body_end_abs
                else:
                    current_pos = spec_start + spec_match.end()
            except ValueError:
                current_pos = spec_start + spec_match.end()


        func_pattern = r'(?:pub\s+)?(?:exec\s+)?fn\s+([a-zA-Z0-9_]+)\s*(\([^)]*\))\s*(?:->\s*([^{]+))?\s*(?:(requires|ensures)[^{]*)?\{'
        matches = list(re.finditer(func_pattern, content, re.DOTALL))


        if function_index >= len(matches):
            return None

        match = matches[function_index]
        func_name = match.group(1)

        body_start = match.end() - 1
        open_braces = 1
        body_end = -1
        for i in range(body_start + 1, len(content)):
            if content[i] == '{':
                open_braces += 1
            elif content[i] == '}':
                open_braces -= 1
                if open_braces == 0:
                    body_end = i
                    break

        if body_end == -1:
            return None

        full_function = content[match.start():body_end + 1]
        header_end = match.end() - 1
        header = content[match.start():header_end]

        spec_keywords = r'(requires|ensures|recommends|decreases)'
        spec_match = re.search(spec_keywords, header, re.DOTALL)

        if spec_match:
            signature = header[:spec_match.start()].strip()
            spec = header[spec_match.start():].strip()
        else:
            signature = header.strip()
            spec = ""

        implementation = content[body_start + 1:body_end].strip()

        invariants = cls.extract_invariants(implementation)
        asserts = cls.extract_asserts(implementation)
        loop_contexts = cls.identify_loop_contexts(implementation)


        clean_impl = cls.remove_proof_blocks(implementation)

        clean_impl = re.sub(r'invariant\s+(?:(?!(?:decreases|ensures|requires|while|for|\{)).)+', '', clean_impl,
                            flags=re.DOTALL)

        proof_structure = VerusProofStructure(
            invariants=invariants,
            asserts=asserts,
            loop_contexts=loop_contexts
        )

        return VerusFunction(
            name=func_name,
            signature=signature,
            implementation=clean_impl,
            spec=spec,
            proof_structure=proof_structure,
            spec_functions="\n\n".join(spec_functions)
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
        self.temp_dir = Path(tempfile.mkdtemp(prefix="coq_verify_"))

    def verify(self, *code_parts: str, allow_admitted: bool = False) -> Tuple[bool, str]:

        valid_parts = [part for part in code_parts if part and isinstance(part, str)]
        if not valid_parts:
            return False, "No valid code parts to verify"

        full_code = self.COMMON_HEADERS + "\n\n" + "\n\n".join(valid_parts)

        if not allow_admitted:
            if re.search(r'\b(Admitted|Abort)\s*\.', full_code):
                return False, "Code contains Admitted or Abort but allow_admitted=False"
        with tempfile.NamedTemporaryFile(mode='w+', suffix='.v', delete=False, encoding='utf-8') as temp_f:
            temp_f.write(full_code)
            temp_filename = temp_f.name
        try:
            result = subprocess.run(
                [self.coqc_path, "-q", temp_filename],
                capture_output=True, text=True, check=False, encoding='utf-8', timeout=30)
            is_valid = result.returncode == 0
            error_message = "" if is_valid else result.stderr.strip()
            return is_valid, error_message
        except FileNotFoundError:
            return False, f"FATAL: '{self.coqc_path}' not found."
        except subprocess.TimeoutExpired:
            return False, "Validation timed out."
        except Exception as e:
            return False, f"Unexpected validation error: {e}"
        finally:
            if os.path.exists(temp_filename): os.remove(temp_filename)

    def cleanup(self):

        if self.temp_dir.exists():
            shutil.rmtree(self.temp_dir)


class EnhancedLLMClient:


    def __init__(self, config: PipelineConfig):
        self.config = config
        self.use_litellm = config.use_litellm and LITELLM_AVAILABLE

        if self.use_litellm:
            logging.info("Using LiteLLM backend")


        else:
            logging.info("Using OpenAI client backend")
            try:
                from openai import OpenAI, APIError
                self.client = OpenAI(
                    api_key=config.api_key,
                    base_url=config.base_url
                )
                self.APIError = APIError
            except ImportError:
                raise ImportError("OpenAI library required: pip install openai")

    def _generate_litellm(self,  messages: list[Message], n: int,
                         temperature: float, top_p: float) -> List[str]:


        common_params = {
            "model": self.config.model,
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
        }


        if self.config.base_url:
            common_params["base_url"] = self.config.base_url
        if self.config.api_key:
            common_params["api_key"] = self.config.api_key


        if "n" in self.config.unsupported_params:
            logging.info(f"Model '{self.config.model}' doesn't support 'n', using {n} concurrent requests")


            try:
                from weave.trace.util import ContextAwareThreadPoolExecutor
                executor_class = ContextAwareThreadPoolExecutor
            except ImportError:
                from concurrent.futures import ThreadPoolExecutor
                executor_class = ThreadPoolExecutor

            def single_request():
                try:
                    response = completion(**common_params)
                    return response.choices[0].message.content.strip()
                except Exception as e:
                    logging.warning(f"Single request failed: {e}")
                    return None

            with executor_class(max_workers=min(n, 20)) as executor:
                futures = [executor.submit(single_request) for _ in range(n)]
                concurrent.futures.wait(futures)
                results = [f.result() for f in futures if f.result() is not None]

            return results
        else:
            logging.info(f"Model '{self.config.model}' supports 'n', making single request with n={n}")


            try:
                response = completion(**common_params, n=n)
                return [choice.message.content.strip() for choice in response.choices]
            except (UnsupportedParamsError, BadRequestError) as e:
                logging.warning(f"'n' parameter failed, falling back to concurrent: {e}")

                if "n" not in self.config.unsupported_params:
                    self.config.unsupported_params.append("n")
                return self._generate_litellm(messages, n, temperature, top_p)

    def _generate_openai(self, messages: list[Message], n: int,
                        temperature: float, top_p: float) -> List[str]:

        try:
            response = self.client.chat.completions.create(
                model=self.config.model,
                messages=messages,
                n=n,
                temperature=temperature,
                top_p=top_p
            )
            return [choice.message.content.strip() for choice in response.choices]
        except Exception as e:
            logging.error(f"OpenAI generation failed: {e}")
            return []

    def generate(self, prompt: str, n: int = 1,
                 temperature: float = None, top_p: float = None) -> List[str]:

        if temperature is None:
            temperature = self.config.temperature
        if top_p is None:
            top_p = self.config.top_p


        messages = [
            SystemMessage(role="system", content="You are an expert in formal verification, Verus, and Coq."),
            UserMessage(role="user", content=prompt),
        ]

        for attempt in range(self.config.api_retry_attempts):
            try:
                if self.use_litellm:
                    completions = self._generate_litellm(messages, n, temperature, top_p)
                else:
                    completions = self._generate_openai(messages, n, temperature, top_p)

                if completions:
                    logging.info(f"Generated {len(completions)} completions")
                    return completions

            except Exception as e:
                logging.warning(f"API call failed (attempt {attempt + 1}/{self.config.api_retry_attempts}): {e}")
                if attempt < self.config.api_retry_attempts - 1:
                    time.sleep(self.config.api_retry_delay * (attempt + 1))

        logging.error("API call failed after all retries")
        return []

    @staticmethod
    def extract_coq_code(raw_output: str) -> str:

        if not raw_output:
            return ""

        match = re.search(r'```coq\s*(.*?)\s*```', raw_output, re.DOTALL)
        if match:
            return match.group(1).strip()

        return raw_output.strip()


class PromptManager:


    def __init__(self, prompt_dir: Path):
        self.prompt_dir = prompt_dir
        self.prompts = {}
        self._load_prompts()

    def _load_prompts(self):

        if not self.prompt_dir.exists():
            logging.warning(f"Prompt directory not found: {self.prompt_dir}")
            return

        for file in self.prompt_dir.glob("*.txt"):
            key = file.stem
            self.prompts[key] = file.read_text(encoding='utf-8')

        logging.info(f"Loaded prompts: {list(self.prompts.keys())}")

    def get_prompt(self, stage: str, **kwargs) -> str:

        template = self.prompts.get(stage, "")
        if not template:
            raise ValueError(f"Prompt template not found: {stage}")


        result = template
        for key, value in kwargs.items():
            placeholder = "{" + key + "}"
            if placeholder in result:

                result = result.replace(placeholder, str(value))

        return result


class EnhancedTranslationPipeline:


    def __init__(self, config: PipelineConfig):
        self.config = config
        self.db = TranslationDatabase(config.output_database_file)
        self.verifier = CoqVerifier(config.coqc_path, config.coq_timeout)
        self.llm = EnhancedLLMClient(config)
        self.prompts = PromptManager(config.prompt_directory)
        self.parser = VerusParser()

    def _validate_candidate(self, candidate_idx: int, raw_output: str,
                           base_code_parts: List[str],
                           allow_admitted: bool) -> Tuple[int, Optional[str], Optional[str]]:

        extracted_code = self.llm.extract_coq_code(raw_output)

        if not extracted_code:
            return (candidate_idx, None, "Empty code after extraction")

        is_valid, error_msg = self.verifier.verify(
            *base_code_parts, extracted_code,
            allow_admitted=allow_admitted
        )

        if is_valid:
            return (candidate_idx, extracted_code, None)
        else:
            return (candidate_idx, None, error_msg)

    def _clean_spec_statement(self, spec_text: str) -> str:

        if not isinstance(spec_text, str):
            return ""


        cleaned_text = re.split(r'\s*Proof\.', spec_text, flags=re.IGNORECASE | re.DOTALL)[0]

        return cleaned_text.strip()

    def _generate_and_select_best(self, prompt: str, stage_name: str,
                                  num_rollouts: int, base_code_parts: List[str],
                                  allow_admitted: bool = False) -> Tuple[Optional[str], int, Optional[str], List[str]]:

        logging.info(f"{stage_name}: Generating {num_rollouts} candidates")


        raw_outputs = self.llm.generate(prompt, n=num_rollouts)

        if not raw_outputs:
            return None, -1, "API call failed", []

        logging.info(f"{stage_name}: Received {len(raw_outputs)} candidates, validating in parallel")


        validate_fn = partial(
            self._validate_candidate,
            base_code_parts=base_code_parts,
            allow_admitted=allow_admitted
        )

        with concurrent.futures.ThreadPoolExecutor(max_workers=self.config.validation_workers) as executor:
            futures = [
                executor.submit(validate_fn, idx, raw)
                for idx, raw in enumerate(raw_outputs)
            ]
            results = [f.result() for f in concurrent.futures.as_completed(futures)]


        results.sort(key=lambda x: x[0])


        for idx, code, error in results:
            if code is not None:
                logging.info(f"{stage_name}: Selected candidate {idx}/{len(raw_outputs)}")
                return code, idx, None, raw_outputs


        error_summary = "\n".join([
            f"Candidate {idx}: {error[:]}"
            for idx, _, error in results if error
        ])

        logging.warning(f"{stage_name}: No valid candidate found among {len(raw_outputs)} attempts")

        return None, -1, f"All {len(raw_outputs)} candidates failed:\n{error_summary}", raw_outputs

    def stage1_functionalization(self, verus_func: VerusFunction) -> Tuple[Optional[str], int, Optional[str], List[str]]:

        logging.info(f"Stage 1: Functionalization for {verus_func.name}")

        prompt = self.prompts.get_prompt(
            "stage1_functionalization",
            signature=verus_func.signature,
            implementation=verus_func.implementation
        )

        return self._generate_and_select_best(
            prompt, "Stage1",
            self.config.num_rollouts_stage1,
            [],
            allow_admitted=False
        )

    def stage2_specification_mapping(self, verus_func: VerusFunction,
                                     coq_impl: str) -> Tuple[Optional[str], int, Optional[str], List[str]]:

        logging.info(f"Stage 2: Specification mapping for {verus_func.name}")

        full_spec = verus_func.spec
        if verus_func.spec_functions:
            full_spec = f"{verus_func.spec_functions}\n\n{verus_func.spec}"


        prompt = self.prompts.get_prompt(
            "stage2_specification",
            function_name=verus_func.name,
            coq_impl=coq_impl,
            verus_spec=full_spec
        )
        return self._generate_and_select_best(
            prompt, "Stage2",
            self.config.num_rollouts_stage2,
            [coq_impl],
            allow_admitted=True
        )

    def stage3_proof_triangulation(self, verus_func: VerusFunction,
                                   coq_impl: str, coq_spec: str) -> Tuple[Optional[str], int, Optional[str], List[str]]:

        logging.info(f"Stage 3: Proof triangulation for {verus_func.name}")

        invariants_info = json.dumps(verus_func.proof_structure.invariants, indent=2)
        asserts_info = json.dumps(verus_func.proof_structure.asserts, indent=2)
        loops_info = json.dumps(verus_func.proof_structure.loop_contexts, indent=2)


        prompt = self.prompts.get_prompt(
            "stage3_proof_sketch",
            coq_impl=coq_impl,
            coq_spec=coq_spec,
            verus_invariants=invariants_info,
            verus_asserts=asserts_info
        )

        return self._generate_and_select_best(
            prompt, "Stage3",
            self.config.num_rollouts_stage3,
            [coq_impl, coq_spec],
            allow_admitted=True
        )

    def translate_function(self, problem_id: str, verus_code: str) -> TranslationRecord:

        record = TranslationRecord(
            id=problem_id,
            verus_code=verus_code,
            status=TranslationStatus.PENDING.value
        )


        verus_func = self.parser.parse_function(verus_code)
        if not verus_func:
            record.status = TranslationStatus.PARSING_FAILED.value
            record.error_message = "Failed to parse Verus function"
            return record


        record.verus_function_name = verus_func.name
        record.verus_signature = verus_func.signature
        record.verus_impl = verus_func.implementation
        record.verus_spec = verus_func.spec
        record.verus_invariants = json.dumps(verus_func.proof_structure.invariants)
        record.verus_asserts = json.dumps(verus_func.proof_structure.asserts)


        coq_impl, selected_idx, error, raw_outputs = self.stage1_functionalization(verus_func)
        record.num_rollouts_stage1 = len(raw_outputs)
        record.selected_rollout_stage1 = selected_idx

        if not coq_impl:
            record.status = TranslationStatus.STAGE1_FAILED.value
            record.failed_stage = "stage1"
            record.error_message = error
            record.failed_raw_output = json.dumps(raw_outputs[:8])
            return record

        record.coq_implementation = coq_impl


        coq_spec, selected_idx, error, raw_outputs = self.stage2_specification_mapping(verus_func, coq_impl)
        record.num_rollouts_stage2 = len(raw_outputs)
        record.selected_rollout_stage2 = selected_idx

        if not coq_spec:
            record.status = TranslationStatus.STAGE2_FAILED.value
            record.failed_stage = "stage2"
            record.error_message = error
            record.failed_raw_output = json.dumps(raw_outputs[:8])
            return record

        coq_spec = self._clean_spec_statement(coq_spec)
        record.coq_specification = coq_spec


        coq_sketch, selected_idx, error, raw_outputs = self.stage3_proof_triangulation(
            verus_func, coq_impl, coq_spec
        )
        record.num_rollouts_stage3 = len(raw_outputs)
        record.selected_rollout_stage3 = selected_idx

        if not coq_sketch:
            record.status = TranslationStatus.STAGE3_FAILED.value
            record.failed_stage = "stage3"
            record.error_message = error
            record.failed_raw_output = json.dumps(raw_outputs[:8])
            return record

        record.coq_proof_sketch = coq_sketch
        record.status = TranslationStatus.SUCCESS.value

        return record

    def cleanup(self):

        self.verifier.cleanup()


def load_dataset(input_file: str) -> List[Dict[str, str]]:

    logging.info(f"Loading dataset from: {input_file}")

    file_ext = Path(input_file).suffix.lower()
    problems = []

    try:
        if file_ext == '.parquet':

            logging.info("Detected Parquet format (old dataset)")
            df = pd.read_parquet(input_file)

            for _, row in df.iterrows():
                extra_info = row.get('extra_info')
                if isinstance(extra_info, dict):
                    verus_code = extra_info.get('input', '')
                    problem_id = str(extra_info.get('index', ''))

                    if verus_code and problem_id:
                        verus_code = re.sub(r'^\s*```rust\n', '', verus_code.strip())
                        verus_code = re.sub(r'\n```\s*$', '', verus_code)

                        problems.append({
                            "id": problem_id,
                            "verus_code": verus_code
                        })

        elif file_ext == '.json':

            logging.info("Detected JSON format (new dataset)")
            with open(input_file, 'r', encoding='utf-8') as f:
                data = json.load(f)

            if not isinstance(data, list):
                logging.error("JSON file must contain a list of objects")
                return []

            for idx, item in enumerate(data):
                if not isinstance(item, dict):
                    continue


                verus_code = item.get('output', '')


                problem_id = item.get('id', str(idx))

                if verus_code:

                    verus_code = re.sub(r'^\s*```rust\n', '', verus_code.strip())
                    verus_code = re.sub(r'\n```\s*$', '', verus_code)

                    problems.append({
                        "id": problem_id,
                        "verus_code": verus_code,
                        "rewrite_reason": item.get('rewrite_reason', '')
                    })

        else:
            logging.error(f"Unsupported file format: {file_ext}. Only .parquet and .json are supported.")
            return []

    except FileNotFoundError:
        logging.error(f"File not found: {input_file}")
        return []
    except json.JSONDecodeError as e:
        logging.error(f"Failed to parse JSON file: {e}")
        return []
    except Exception as e:
        logging.error(f"Error loading dataset: {e}")
        return []

    logging.info(f"Loaded {len(problems)} problems from {file_ext} format")
    return problems


def process_problem(problem: Dict[str, str], config: PipelineConfig):

    problem_id = problem["id"]
    verus_code = problem["verus_code"]

    try:
        pipeline = EnhancedTranslationPipeline(config)
        record = pipeline.translate_function(problem_id, verus_code)
        pipeline.db.save_record(record)
        pipeline.cleanup()

        logging.info(f"Completed {problem_id}: {record.status} "
                    f"(rollouts: {record.num_rollouts_stage1}/{record.num_rollouts_stage2}/{record.num_rollouts_stage3})")

    except Exception as e:
        logging.error(f"Fatal error processing {problem_id}: {e}")
        import traceback
        traceback.print_exc()


def generate_report(db_path: str):

    if not os.path.exists(db_path):
        print("Database not found")
        return

    try:
        conn = sqlite3.connect(db_path)


        df_status = pd.read_sql_query(
            "SELECT status, COUNT(*) as count FROM translations GROUP BY status",
            conn
        )


        df_rollouts = pd.read_sql_query(
            """SELECT 
                AVG(num_rollouts_stage1) as avg_rollouts_s1,
                AVG(num_rollouts_stage2) as avg_rollouts_s2,
                AVG(num_rollouts_stage3) as avg_rollouts_s3,
                AVG(selected_rollout_stage1) as avg_selected_s1,
                AVG(selected_rollout_stage2) as avg_selected_s2,
                AVG(selected_rollout_stage3) as avg_selected_s3
            FROM translations WHERE status = 'success'""",
            conn
        )

        conn.close()

        total = df_status['count'].sum()
        if total == 0:
            print("No records in database")
            return

        success = df_status[df_status['status'] == 'success']['count'].sum()
        success_rate = (success / total) * 100 if total > 0 else 0

        print("\n" + "=" * 70)
        print("VERUS TO COQ TRANSLATION PIPELINE V2 - SUMMARY REPORT")
        print("=" * 70)
        print(f"Total Problems: {total}")
        print(f"Successful: {success} ({success_rate:.2f}%)")
        print("-" * 70)
        print("Status Breakdown:")

        for _, row in df_status.iterrows():
            rate = (row['count'] / total) * 100
            print(f"  {row['status']:20s}: {row['count']:4d} ({rate:5.2f}%)")

        if not df_rollouts.empty:
            print("-" * 70)
            print("Multi-Rollout Statistics (Successful translations):")
            row = df_rollouts.iloc[0]
            print(f"  Stage 1 - Avg rollouts: {row['avg_rollouts_s1']:.1f}, Avg selected: {row['avg_selected_s1']:.1f}")
            print(f"  Stage 2 - Avg rollouts: {row['avg_rollouts_s2']:.1f}, Avg selected: {row['avg_selected_s2']:.1f}")
            print(f"  Stage 3 - Avg rollouts: {row['avg_rollouts_s3']:.1f}, Avg selected: {row['avg_selected_s3']:.1f}")

        print("=" * 70)

    except Exception as e:
        print(f"Error generating report: {e}")


def main():
    parser = argparse.ArgumentParser(
        description="Verus to Coq Three-Stage Translation Pipeline V2 (with Multi-Rollout)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Enhanced Features:
  - Multi-rollout generation for higher success rate
  - LiteLLM integration for flexible provider support
  - Parallel validation of candidates
  - Configurable rollout counts per stage
        """
    )

    parser.add_argument("--input", type=str,
                       default=PipelineConfig.input_file,
                       help="Input file (supports .parquet or .json format)")
    parser.add_argument("--output-db", type=str,
                       default=PipelineConfig.output_database_file,
                       help="Output database file")
    parser.add_argument("--workers", type=int, default=PipelineConfig.max_workers,
                       help="Number of parallel workers")
    parser.add_argument("--problem-id", type=str,
                       help="Process single problem ID")
    parser.add_argument("--report-only", action="store_true",
                       help="Only generate report from existing database")


    parser.add_argument("--rollouts-stage1", type=int, default=8,
                       help="Number of rollouts for stage 1")
    parser.add_argument("--rollouts-stage2", type=int, default=8,
                       help="Number of rollouts for stage 2")
    parser.add_argument("--rollouts-stage3", type=int, default=8,
                       help="Number of rollouts for stage 3")


    parser.add_argument("--use-litellm", action="store_true", default=True,
                       help="Use LiteLLM backend (default: True)")
    parser.add_argument("--no-litellm", action="store_false", dest="use_litellm",
                       help="Don't use LiteLLM, use OpenAI client instead")
    parser.add_argument("--unsupported-params", type=str, nargs="+", default=[],
                       help="List of unsupported parameters (e.g., 'n' for models that don't support it)")

    args = parser.parse_args()


    config = PipelineConfig(
        input_file=args.input,
        output_database_file=args.output_db,
        max_workers=args.workers,
        num_rollouts_stage1=args.rollouts_stage1,
        num_rollouts_stage2=args.rollouts_stage2,
        num_rollouts_stage3=args.rollouts_stage3,
        use_litellm=args.use_litellm,

    )

    setup_logging(config.log_file)

    if args.report_only:
        generate_report(config.output_database_file)
        return

    logging.info("=" * 70)
    logging.info("VERUS TO COQ TRANSLATION PIPELINE V2 STARTED")
    logging.info(f"Multi-rollout: Stage1={config.num_rollouts_stage1}, "
                f"Stage2={config.num_rollouts_stage2}, Stage3={config.num_rollouts_stage3}")
    logging.info(f"LiteLLM: {config.use_litellm}, Unsupported params: {config.unsupported_params}")
    logging.info("=" * 70)


    problems = load_dataset(config.input_file)
    if not problems:
        logging.error("No problems loaded")
        return


    db = TranslationDatabase(config.output_database_file)
    processed_ids = db.get_processed_ids()

    if args.problem_id:
        problems = [p for p in problems if p["id"] == args.problem_id]
    else:
        problems = [p for p in problems if p["id"] not in processed_ids]

    logging.info(f"Problems to process: {len(problems)}")

    if not problems:
        print("All problems already processed")
        generate_report(config.output_database_file)
        return


    start_time = time.time()

    worker_fn = partial(process_problem, config=config)

    with concurrent.futures.ProcessPoolExecutor(max_workers=config.max_workers) as executor:
        list(tqdm(
            executor.map(worker_fn, problems),
            total=len(problems),
            desc="Translation Progress"
        ))

    elapsed = time.time() - start_time
    logging.info(f"Pipeline completed in {elapsed:.2f}s")


    generate_report(config.output_database_file)


if __name__ == "__main__":
    main()
