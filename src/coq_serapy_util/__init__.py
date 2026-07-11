from dataclasses import dataclass, field
import itertools
from re import Match, Pattern
import re
import time
import traceback
from typing import Dict, Optional, Set, Tuple, Union, List
import coq_serapy as c
import subprocess
import os
import sexpdata
from contextlib import contextmanager
from pathlib import Path
import typing as t
from serde import serde
from src.utils import get_logger, ensure_not_none
from src.config import CONFIG

from .feedback import FeedbackMessage
from .default_ltacs import DEFAULT_LTACS
from ._serapi_workarounds import (
    maybe_patch_tolerate_spurious_ack,
    maybe_patch_skip_feedback_before_answer,
)


LOGGER = get_logger("coq_serapy_util")
OPAM_SWITCH_LOGGER = get_logger("opam-switch")

ENDING_COMMANDS = ["Qed.", "Admitted.", "Abort."]


CoqVersion = t.Literal["8.10", "8.11", "8.12", "8.13", "8.18", "8.20"]
COQ_VERSION = ["8.10", "8.11", "8.12", "8.13", "8.18", "8.20"]


section_regex = re.compile(r"Section\s+(\w+)")


def _is_per_example_timeout(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) and exc.__class__.__name__ == "PerExampleTimeoutError"


def get_section_name_from_command(command: str) -> t.Optional[str]:
    section_match = section_regex.match(command)
    if section_match:
        return section_match.group(1)
    return None


@serde
@dataclass(frozen=True)
class LemmaLocation:
    project_name: str
    file_name: str
    lemma_name: str
    section_names: List[str] = field(default_factory=list)
    coq_version: CoqVersion = "8.12"

    def __hash__(self):
        return hash(
            (
                self.project_name,
                self.file_name,
                self.lemma_name,
                tuple(self.section_names),
                self.coq_version,
            )
        )

    @property
    def prelude(self) -> str:
        path = Path(CONFIG.ROOT_DIR) / CONFIG.PROJECTS_ROOT / self.project_name
        return str(path.resolve())

    @property
    def module_name(self) -> str:
        return self.file_name.split("/")[-1].split(".")[0]

    @property
    def path(self) -> Path:
        return (
            Path(CONFIG.ROOT_DIR)
            / CONFIG.PROJECTS_ROOT
            / self.project_name
            / self.file_name
        )

    def preceding_lemmas(self, proposition_command: Optional[str] = None) -> List[str]:
        path = self.path
        commands = self.file_commands(proposition_command)
        return [
            lemma
            for _, lemma in c.coq_util.lemmas_in_file(str(path.resolve()), commands)
        ]

    def __commands_before_lemma(self, proposition_command: Optional[str] = None):
        def _proposition_matches(orig_cmd: str, prop_cmd: str) -> bool:
            if orig_cmd == prop_cmd:
                return True
            try:
                if normalize_whitespace(orig_cmd) == normalize_whitespace(prop_cmd):
                    return True
            except Exception:
                pass
            try:
                if normalize_whitespace(kill_comments(orig_cmd)) == normalize_whitespace(
                    kill_comments(prop_cmd)
                ):
                    return True
            except Exception:
                pass
            return False

        def _find_lemma_index(commands_and_lines: List[Tuple[str, int]]) -> Tuple[int, str, int]:
            seen_sections: List[str] = []

            def in_target_sections() -> bool:
                return len(seen_sections) == len(self.section_names)

            for idx, (raw_cmd, line_no) in enumerate(commands_and_lines):
                simplified = c.coq_util.kill_comments(raw_cmd).strip()

                sec = get_section_name_from_command(simplified)
                if sec is not None:
                    next_expected = len(seen_sections)
                    if next_expected < len(self.section_names) and sec == self.section_names[next_expected]:
                        seen_sections.append(sec)

                end_match = re.match(r"End\s+(\w+)\.", simplified)
                if end_match is not None and len(seen_sections) > 0:
                    if end_match.group(1) == seen_sections[-1]:
                        seen_sections.pop()

                if not in_target_sections():
                    continue

                try:
                    lemma_name = c.coq_util.lemma_name_from_statement(simplified)
                except Exception:
                    continue

                if lemma_name != self.lemma_name:
                    continue

                if proposition_command is None:
                    return idx, raw_cmd, line_no

                if _proposition_matches(raw_cmd, proposition_command):
                    return idx, raw_cmd, line_no

            if proposition_command is not None:
                candidates: List[Tuple[int, str, int]] = []
                seen_sections = []

                for idx, (raw_cmd, line_no) in enumerate(commands_and_lines):
                    simplified = c.coq_util.kill_comments(raw_cmd).strip()

                    sec = get_section_name_from_command(simplified)
                    if sec is not None:
                        next_expected = len(seen_sections)
                        if next_expected < len(self.section_names) and sec == self.section_names[next_expected]:
                            seen_sections.append(sec)

                    end_match = re.match(r"End\s+(\w+)\.", simplified)
                    if end_match is not None and len(seen_sections) > 0:
                        if end_match.group(1) == seen_sections[-1]:
                            seen_sections.pop()

                    if len(seen_sections) != len(self.section_names):
                        continue

                    try:
                        lemma_name = c.coq_util.lemma_name_from_statement(simplified)
                    except Exception:
                        continue

                    if lemma_name == self.lemma_name:
                        candidates.append((idx, raw_cmd, line_no))

                if len(candidates) == 1:
                    idx, raw_cmd, line_no = candidates[0]
                    LOGGER.warning(
                        "Lemma proposition_command did not match any statement; falling back to lemma_name-only match (unique in scope).",
                        extra={
                            "project_name": self.project_name,
                            "file_name": self.file_name,
                            "lemma_name": self.lemma_name,
                            "section_names": self.section_names,
                            "line_number": line_no,
                            "proposition_command": normalize_whitespace(proposition_command),
                        },
                    )
                    return idx, raw_cmd, line_no

                if len(candidates) > 1:
                    raise ValueError(
                        f"Ambiguous lemma match for {self.lemma_name}: proposition_command didn't match and lemma_name appears {len(candidates)} times in the target scope."
                    )

            raise ValueError(
                f"Could not locate lemma {self.lemma_name} in {self.file_name} (sections={self.section_names})."
            )

        path = self.path
        with open(path, "r") as file:
            file_contents: str = file.read()
            commands_and_line_numbers = read_commands(file_contents)

        LOGGER.debug(
            "scanned commands for lemma location",
            extra={
                "num_commands": len(commands_and_line_numbers),
                "path": str(path),
                "section_names": self.section_names,
                "lemma_name": self.lemma_name,
                "has_proposition_command": proposition_command is not None,
            },
        )

        lemma_idx, lemma_raw, lemma_line = _find_lemma_index(commands_and_line_numbers)

        for raw_cmd, line_no in commands_and_line_numbers[:lemma_idx]:
            yield c.coq_util.kill_comments(raw_cmd).strip(), line_no

        return c.coq_util.kill_comments(lemma_raw).strip(), lemma_line

    def file_commands(self, proposition_command: Optional[str] = None) -> List[str]:
        ans: t.List[str] = []
        for command, _ in self.__commands_before_lemma(proposition_command):
            ans.append(command)
        return ans

    def lemma_line_number(self, proposition_command: Optional[str] = None) -> int:
        try:
            gen = self.__commands_before_lemma(proposition_command)
            while True:
                next(gen)
        except StopIteration as e:
            return e.value[1]

    def preceding_contents(self, proposition_command: Optional[str] = None) -> str:
        path = self.path
        with open(path, "r") as file:
            file_contents: str = file.read()
            lines = file_contents.split("\n")

        return "\n".join(lines[: self.lemma_line_number(proposition_command)])


NO_SUCH_GOAL_REGEX = re.compile(
    r"^No such goal. Focus next goal with bullet ([\-\+\*]+).$"
)
WRONG_BULLET_REGEX = re.compile(
    r"^\[Focus\] Wrong bullet (?:[\-\*\+]+): Expecting ([\-\*\+]+)\.$"
)
WRONG_BULLET_NOT_FINISHED_REGEX = re.compile(
    r"^\[Focus\] Wrong bullet (?:[\-\*\+]+): Current bullet (?:[\-\*'+]+) is not finished\.$"
)

ATTEMPT_TO_SAVE_INCOMPLETE_PROOF_REGEX = (
    r"^\s*\(in proof [A-Za-z_']+\): Attempt to save an incomplete proof[\s.]*$"
)
ATTEMPT_TO_SAVE_GIVEN_UP_REGEX = (
    r"^\s*\(in proof [A-Za-z_']+\): Attempt to save a proof with given up goals.[.\s]*$"
)


@dataclass(frozen=True)
class CoqError:
    message: str
    token: str
    line_number: int
    context: Optional[c.contexts.ProofContext] = None

    @property
    def is_bullet_error(self) -> bool:
        return self.expected_bullet is not None

    @property
    def expected_bullet(self) -> t.Optional[str]:
        match = NO_SUCH_GOAL_REGEX.match(self.normalized_message)
        if match is not None:
            return match.group(1)

        match = WRONG_BULLET_REGEX.match(self.normalized_message)
        if match is not None:
            return match.group(1)

        return None

    @property
    def normalized_message(self) -> str:
        return self.message.replace("\n", " ").strip()

    @property
    def normalized_token(self) -> str:
        return self.token.strip()

    @property
    def is_attempt_to_save_incomplete_proof(self) -> bool:
        return (
            re.match(ATTEMPT_TO_SAVE_INCOMPLETE_PROOF_REGEX, self.normalized_message)
            is not None
            or re.match(ATTEMPT_TO_SAVE_GIVEN_UP_REGEX, self.normalized_message)
            is not None
        ) and self.normalized_token == "Qed."

    @property
    def is_current_bullet_not_finished(self) -> bool:
        return (
            re.match(WRONG_BULLET_NOT_FINISHED_REGEX, self.normalized_message)
            is not None
        )


CoqResult = t.Union[c.contexts.ProofContext, CoqError]


class Coq:
    coq: c.coq_agent.CoqAgent
    lemma_location: Optional[LemmaLocation]
    proposition_command: Optional[str]
    num_statements_executed = 0
    num_cancel_lasts_executed = 0
    exited = False
    __notations_on = False

    def __init__(
        self,
        lemma_location: Optional[LemmaLocation] = None,
        proposition_command: Optional[str] = None,
    ) -> None:
        self.lemma_location = lemma_location
        self.proposition_command = proposition_command
        self.__setup_coq()

    @property
    def __coq_version(self) -> CoqVersion:
        return self.lemma_location.coq_version if self.lemma_location else "8.12"

    def __setup_coq(self):
        if self.lemma_location is None:
            prelude = "."
        else:
            prelude = self.lemma_location.prelude

        module_name = (
            self.lemma_location.module_name if self.lemma_location else "MyModule"
        )
        with switch(self.__coq_version) as _:
            self.coq = c.SerapiInstance(["sertop", "--implicit"], module_name, prelude)

        try:
            backend = t.cast(c.serapi_backend.CoqSeraPyInstance, self.coq.backend)
            timeout_env = os.environ.get("COQ_SERAPI_BACKEND_TIMEOUT", "").strip()
            if timeout_env:
                backend.timeout = float(timeout_env)
            else:
                backend.timeout = max(float(getattr(backend, "timeout", 30)), 60.0)
        except Exception:
            pass

        try:
            maybe_patch_tolerate_spurious_ack(self.coq.backend)
            maybe_patch_skip_feedback_before_answer(self.coq.backend)
        except Exception:
            pass

        if self.lemma_location is None:
            return

        file_commands = self.lemma_location.file_commands(self.proposition_command)
        if file_commands is None:
            return

        for command in file_commands:
            LOGGER.debug('running file prefix command: "' + command + '"')
            self.coq.run_stmt(command)

    def teardown(self):
        if self.exited:
            return

        if not hasattr(self, "coq") or self.coq is None:
            self.exited = True
            return

        try:
            LOGGER.debug(
                "tearing down coq_serapy",
                extra={"pid": t.cast(t.Any, self.coq.backend)._proc.pid},
            )
        except Exception:
            pass

        try:
            self.coq.backend.close()
        except Exception:
            pass
        try:
            self.coq.kill()
        except Exception:
            pass

        self.exited = True

    def __del__(self):
        self.teardown()

    def run_preamble(self, preamble: str) -> None:
        commands = code_commands(preamble)
        while len(commands) > 0:
            command, _ = commands.pop(0)
            LOGGER.debug('running command: "' + command + '"')
            self.coq.run_stmt(command)

    @property
    def notations_on(self) -> bool:
        return self.__notations_on

    @notations_on.setter
    def notations_on(self, on: bool):
        self.__notations_on = on
        if on:
            self.run_preamble("Set Printing Notations.")
        else:
            self.run_preamble("Unset Printing Notations.")

    def run_code(self, code: str) -> CoqResult:
        run_iterator = self.run_code_iter(code)
        try:
            while True:
                result = next(run_iterator)
                if isinstance(result, CoqError):
                    return result
        except StopIteration as e:
            return e.value

    def _serapi_diag_enabled(self) -> bool:
        return os.environ.get("COQ_SERAPI_DIAG", "").strip() not in ("", "0", "false", "False")

    def _serapi_dump(self, *, when: str, command: str, line_number: int, exc: t.Optional[BaseException] = None):
        if not self._serapi_diag_enabled():
            return

        backend = t.cast(c.serapi_backend.CoqSeraPyInstance, self.coq.backend)

        try:
            feedbacks = getattr(backend, "feedbacks", None)
            feedback_string = getattr(backend, "feedback_string", "")
            queued_messages = getattr(backend, "messages", None)
        except Exception:
            feedbacks = None
            feedback_string = ""
            queued_messages = None

        extracted: t.List[str] = []
        if isinstance(feedbacks, list):
            for fb in feedbacks[:50]:
                try:
                    strs = c.serapi_backend.searchStrsInMsg(fb)
                    if strs:
                        extracted.append(strs[0][:2000])
                except Exception:
                    try:
                        from .feedback import extract_strings_from_sexp

                        strs2 = extract_strings_from_sexp(fb)
                        if strs2:
                            extracted.append(" | ".join(strs2[:8]))
                    except Exception:
                        continue

        LOGGER.warning(
            "SERAPI_DIAG",
            extra={
                "when": when,
                "command": command,
                "line_number": line_number,
                "exc": repr(exc) if exc else None,
                "feedback_len": len(feedbacks) if isinstance(feedbacks, list) else None,
                "feedback_string": feedback_string,
                "feedback_extracted": extracted[:20],
                "queued_messages_len": len(queued_messages) if isinstance(queued_messages, list) else None,
                "queued_messages_tail": (queued_messages[-20:] if isinstance(queued_messages, list) else None),
                "env_COQ_SERAPI_TOLERATE_ACK": os.environ.get("COQ_SERAPI_TOLERATE_ACK"),
                "env_COQ_SERAPI_SKIP_FEEDBACK_BEFORE_ANSWER": os.environ.get("COQ_SERAPI_SKIP_FEEDBACK_BEFORE_ANSWER"),
                "backend_patched_tolerate_ack": getattr(backend, "__patched_tolerate_ack", None),
                "backend_patched_skip_fb_before_answer": getattr(backend, "__patched_skip_fb_before_answer", None),
            },
        )

    def run_code_iter(self, code: str):
        self.reset()

        commands = code_commands(code)
        context = self.coq.proof_context
        LOGGER.debug("context before running code: " + proof_context_to_str(context))

        while len(commands) > 0:
            (command, line_number) = commands.pop(0)

            if len(commands) == 0:
                if (
                    any(ending_command in command for ending_command in ENDING_COMMANDS)
                    and "Qed." not in command
                ):
                    LOGGER.debug("stopping short of ending command")
                    return context
                elif (
                    "Qed." in command
                    and context is not None
                    and len(context.all_goals) == 0
                ):
                    LOGGER.debug("stopping short of Qed")
                    return context

            LOGGER.debug(
                'running command: "' + command + '"',
                extra={
                    "context": proof_context_to_str(context),
                },
            )

            try:
                self.run_command(command)

                self._serapi_dump(when="after_run_command", command=command, line_number=line_number)

                raw_feedbacks = t.cast(
                    c.serapi_backend.CoqSeraPyInstance, self.coq.backend
                ).feedbacks
                messages = [
                    FeedbackMessage.from_sexp_array(feedback)
                    for feedback in raw_feedbacks
                ]
                LOGGER.debug(
                    "got feedbacks",
                    extra={
                        "feedbacks": messages,
                    },
                )

                context = self.coq.proof_context
                LOGGER.debug(
                    'after running command "' + command + '"',
                    extra={
                        "command": command,
                        "context": proof_context_to_str(context),
                    },
                )
                yield (command, line_number, context)
            except c.coq_backend.CoqException as e:
                self._serapi_dump(when="exception", command=command, line_number=line_number, exc=e)

                LOGGER.debug("Coq Exception: " + str(e))
                LOGGER.debug(
                    "num cancel lasts executed: " + str(self.num_cancel_lasts_executed)
                )
                yield (
                    command,
                    line_number,
                    CoqError(str(e), command, line_number, context),
                )
                context = self.coq.proof_context
                return CoqError(str(e), command, line_number, context)

        return context

    def run_command(self, command: str, timeout_seconds: t.Optional[int] = None):
        LOGGER.debug(
            'running command: "' + command + '"',
            extra={
                "command": command,
                "timeout_seconds": timeout_seconds,
            },
        )
        self.coq.run_stmt(command, timeout=timeout_seconds)
        self.num_statements_executed += 1

    def get_feedbacks(self) -> t.List[FeedbackMessage]:
        raw_feedbacks = t.cast(
            c.serapi_backend.CoqSeraPyInstance, self.coq.backend
        ).feedbacks
        messages = [
            FeedbackMessage.from_sexp_array(feedback) for feedback in raw_feedbacks
        ]
        LOGGER.debug(
            "got feedbacks",
            extra={
                "raw": raw_feedbacks,
                "feedbacks": messages,
                "str": str(raw_feedbacks),
            },
        )
        return [message for message in messages if message is not None]

    def get_feedback_debug_strings(self) -> t.List[str]:
        backend = t.cast(c.serapi_backend.CoqSeraPyInstance, self.coq.backend)
        raw_feedbacks = getattr(backend, "feedbacks", [])
        out: t.List[str] = []

        try:
            for fb in raw_feedbacks:
                strs = c.serapi_backend.searchStrsInMsg(fb)
                for s in strs:
                    if s.strip() != "":
                        out.append(s)
        except Exception:
            out = []

        if not out:
            try:
                from .feedback import extract_strings_from_sexp

                for fb in raw_feedbacks:
                    strs = extract_strings_from_sexp(fb)
                    for s in strs:
                        if s.strip() != "":
                            out.append(s)
            except Exception:
                return []

        seen = set()
        deduped: t.List[str] = []
        for s in out:
            if s not in seen:
                seen.add(s)
                deduped.append(s)
        return deduped

    @property
    def proof_context(self) -> t.Optional[c.contexts.ProofContext]:
        return self.coq.proof_context

    def revert_command(self):
        if self.num_statements_executed == 0:
            LOGGER.warn("no commands left to revert")
            return
        LOGGER.debug("reverting last command")
        self.coq.cancel_last()
        self.num_cancel_lasts_executed += 1

    def reset(self):
        if self.num_statements_executed == 0:
            return

        LOGGER.debug(f"resetting {self.num_statements_executed} statements")
        for _ in range(self.num_statements_executed):
            self.revert_command()
        self.num_statements_executed = 0

    CHECK_OR_PRINT_ERRORS = [
        "not a defined object",
        "Fetching opaque proofs from disk",
        "Can't print",
        "Can't check",
        "not found in the current environment",
    ]

    def check(self, identifier: str) -> Optional[str]:
        max_retries = 2

        for attempt in range(max_retries):
            try:
                return remove_unnecessary_lines_from_definition(
                    self.coq.check_term(identifier)
                )
            except ValueError as e:
                if any(error in str(e) for error in self.CHECK_OR_PRINT_ERRORS):
                    return None
                raise e
            except c.coq_backend.CompletedError:
                return None
            except c.coq_backend.BadResponse as e:
                if any(error in str(e) for error in self.CHECK_OR_PRINT_ERRORS):
                    return None
                raise e
            except c.coq_backend.CoqAnomaly as e:
                error_msg = str(e).lower()
                is_timeout = any(
                    keyword in error_msg
                    for keyword in ("timing out", "timeout", "time limit", "timed out")
                )
                if is_timeout:
                    LOGGER.error(f"Coq check failed for '{identifier}': {e}")
                    try:
                        self.coq.backend.interrupt()
                    except Exception:
                        pass
                    return None
                raise e
            except Exception as e:
                if _is_per_example_timeout(e):
                    raise
                error_msg = str(e).lower()
                is_timeout = any(
                    keyword in error_msg
                    for keyword in ("timing out", "timeout", "time limit", "timed out")
                )
                if is_timeout and attempt < max_retries - 1:
                    LOGGER.warning(
                        f"Coq check general timeout for '{identifier}' (attempt {attempt + 1}/{max_retries}), retrying..."
                    )
                    time.sleep(0.05)
                    continue
                if is_timeout:
                    LOGGER.error(
                        f"Coq check general timeout for '{identifier}' after {max_retries} attempts: {e}"
                    )
                    return None
                raise e

        return None

    def get_lemmas_for_identifiers(self, identifiers: List[str]) -> t.List[str]:
        lemmas = []
        for identifier in identifiers:
            try:
                lemma = self.check(identifier)
                LOGGER.info("lemma", extra={"identifier": identifier, "lemma": lemma})
                if lemma is not None:
                    lemmas.append(lemma)
            except Exception as e:
                if _is_per_example_timeout(e):
                    raise
                LOGGER.error(
                    f"caught error while checking {identifier}: {str(e)}. will continue checking, ignoring this error",
                    extra={
                        "identifier": identifier,
                        "error": str(e),
                        "stacktrace": traceback.format_exc(),
                    },
                )
                self.coq.backend.interrupt()
        return lemmas

    def print(self, identifier: str) -> Optional[str]:
        try:
            return remove_unnecessary_lines_from_definition(
                self.coq.print_term(identifier)
            )
        except ValueError as e:
            self.coq.backend.interrupt()
            if any(error in str(e) for error in self.CHECK_OR_PRINT_ERRORS):
                return None
            raise e
        except c.coq_backend.CompletedError:
            self.coq.backend.interrupt()
            return None
        except c.coq_backend.BadResponse as e:
            self.coq.backend.interrupt()
            if any(error in str(e) for error in self.CHECK_OR_PRINT_ERRORS):
                return None
            raise e

    def __search_arguments(self, identifier: str) -> List[str]:
        identifier_pieces = identifier.split(".")
        quoted_identifier_pieces = [f'\\"{piece}\\"' for piece in identifier_pieces]

        arguments_without_qualifiers = [identifier, " ".join(quoted_identifier_pieces)]
        if self.__coq_version in {"8.10", "8.11"}:
            return arguments_without_qualifiers

        ans = [
            f"{identifier} is:Lemma",
            f"{identifier} is:Theorem",
            " ".join([f"{piece} is:Lemma" for piece in quoted_identifier_pieces]),
            " ".join([f"{piece} is:Theorem" for piece in quoted_identifier_pieces]),
        ]
        return ans

    def search_identifier(self, identifier: str, limit: int = 30) -> List[str]:
        if not identifier:
            return []
        results: List[str] = []
        try:
            raw = self.coq.search_about(identifier)
            for item in raw[: max(1, int(limit))]:
                cleaned = " ".join(str(item).split()).strip()
                if not cleaned:
                    continue
                if cleaned.startswith("Listing only ") or cleaned.startswith("In previous versions"):
                    continue
                results.append(cleaned)
        except Exception as e:
            if _is_per_example_timeout(e):
                raise
            LOGGER.debug(
                f"caught error while searching identifier {identifier}: {str(e)}",
                extra={"identifier": identifier, "error": str(e)},
            )
            try:
                self.coq.backend.interrupt()
            except Exception:
                pass
        return results

    def search(self, identifier: str) -> List[str]:
        search_arguments = self.__search_arguments(identifier)
        LOGGER.debug(
            f"searching for {identifier}",
            extra={"identifier": identifier, "search_arguments": search_arguments},
        )

        results = []
        for search_argument in search_arguments:
            try:
                results += self.coq.search_about(search_argument)
            except Exception as e:
                if _is_per_example_timeout(e):
                    raise
                LOGGER.error(
                    f"caught error while searching for {search_argument}: {str(e)}. will continue searching, ignoring this error",
                    extra={
                        "search_argument": search_argument,
                        "identifier": identifier,
                        "error": str(e),
                        "stacktrace": traceback.format_exc(),
                    },
                )
                self.coq.backend.interrupt()

        return list(set(results))[0:30]

    def locate(self, identifier: str) -> t.Optional[str]:
        try:
            return self.coq.backend.queryVernac(f"Locate {identifier}.")[0].split("\n")[
                0
            ]
        except Exception as e:
            if _is_per_example_timeout(e):
                raise
            LOGGER.error(
                f"caught error while locating {identifier}: {str(e)}. ignoring this error and returning None",
                extra={
                    "identifier": identifier,
                    "error": str(e),
                    "stacktrace": traceback.format_exc(),
                },
            )
            self.coq.backend.interrupt()
            return None

    def ltac_definitions(self) -> List[str]:
        messages = self.coq.backend.queryVernac("Print Ltac Signatures.")
        assert len(messages) == 1
        signatures = messages[0].split("\n")

        signatures = [
            signature for signature in signatures if signature not in DEFAULT_LTACS
        ]
        names = [signature.split(" ")[0] for signature in signatures]
        names = [name for name in names if name.strip() != ""]

        locations = []
        for name in names:
            locations.append(self.locate(name))

        locations_in_this_project = [
            location
            for location in locations
            if location is not None and not location.startswith("Ltac Coq.")
        ]

        tactic_names = [
            location.split(" ")[1].split(".")[-1]
            for location in locations_in_this_project
        ]
        tactic_signatures = [
            signature
            for signature in signatures
            if any(tactic_name in signature for tactic_name in tactic_names)
        ]
        tactic_names = [signature.split(" ")[0] for signature in tactic_signatures]

        tactic_definitions = []
        for name in tactic_names:
            try:
                tactic_definitions.append(
                    self.coq.backend.queryVernac(f"Print Ltac {name}.")[0]
                )
            except c.coq_backend.BadResponse as e:
                LOGGER.error(
                    f"caught error while getting definition of {name}: {str(e)}. ignoring this error and continuing",
                    extra={
                        "name": name,
                        "error": str(e),
                        "stacktrace": traceback.format_exc(),
                    },
                )
                continue
        return tactic_definitions


@contextmanager
def switch(coq_version: CoqVersion):
    switch_name = os.environ.get("QUARRY_COQ_SWITCH") or f"coq-{coq_version}"
    command = ["opam", "env", "--switch", switch_name, "--set-switch", "--sexp"]
    output = subprocess.run(
        command, check=True, capture_output=True, text=True
    ).stdout

    OPAM_SWITCH_LOGGER.debug(" ".join(command), extra={"output": output})

    environment_assignments_sexp = sexpdata.loads(output)
    OPAM_SWITCH_LOGGER.debug(
        "environment assignments sexp",
        extra={"value": environment_assignments_sexp},
    )

    environment_assignments: Dict[str, str] = {
        assignment[0]: assignment[1] for assignment in environment_assignments_sexp
    }
    old_environment_assignments = {
        variable: os.environ.get(variable) for variable in environment_assignments
    }

    def set_env(variable: str, value: Optional[str]):
        if value is None and os.environ.get(variable) is not None:
            del os.environ[variable]
        elif value is None:
            return
        else:
            os.environ[variable] = value

    try:
        for variable, value in environment_assignments.items():
            old_value = old_environment_assignments[variable]
            OPAM_SWITCH_LOGGER.debug(
                "setting environment variable",
                extra={
                    "variable": variable,
                    "old_value": old_value,
                    "new_value": value,
                },
            )
            set_env(variable, value)

        command = "coqc -v"
        output = subprocess.run(
            command, shell=True, check=True, capture_output=True, text=True
        ).stdout
        OPAM_SWITCH_LOGGER.debug("coqc -v", extra={"output": output})

        yield environment_assignments
    finally:
        for variable, value in old_environment_assignments.items():
            OPAM_SWITCH_LOGGER.debug(
                "restoring environment variable",
                extra={
                    "variable": variable,
                    "value": value,
                    "current_value": os.environ.get(variable),
                },
            )
            set_env(variable, value)


def obligation_summary(obligation: c.Obligation) -> str:
    return f"({len(obligation.hypotheses)} HYPS)|-{obligation.goal}"


def code_commands(code: str) -> List[Tuple[str, int]]:
    return [(command[0].strip(), command[1]) for command in read_commands(code)]


def code_lemmas(code: str) -> List[str]:
    return list(
        itertools.chain.from_iterable(
            c.lemmas_defined_by_stmt(command[0]) for command in read_commands(code)
        )
    )


IDENTIFIER_REGEX = r"([a-zA-Z_]+(?:(?:\.)?[a-zA-Z0-9_']+)*)"
NON_IDENTIFIERS = set(
    [
        "forall",
        "exists",
        "Lemma",
        "Theorem",
        "Example",
        "fun",
        "Record",
        "_",
        "Type",
        "Prop",
        "function_scope",
        "Set",
        "nat",
        "with",
        "end",
        "match",
        "in",
        "fix",
        "else",
        "if",
        "then",
        "return",
        "of",
        "at",
        "struct",
        "using",
        "where",
        "Definition",
        "Fixpoint",
        "CoFixpoint",
        "Inductive",
        "CoInductive",
        "Parameter",
        "Parameters",
        "Axiom",
        "Axioms",
        "Variable",
        "Variables",
        "Hypothesis",
        "Hypotheses",
        "Context",
        "Let",
        "Class",
        "Instance",
        "Structure",
        "Variant",
        "Function",
        "Corollary",
        "Proposition",
        "Fact",
        "Remark",
        "Section",
        "End",
        "Module",
        "as",
        "by",
        "let",
        "ltac",
        "proof",
        "generalize",
        "dependent",
        "functional",
        "induction",
        "Nat",
        "Term",
        "Ltac",
    ]
)


def parse_identifiers_in_lemma(lemma: str) -> Set[str]:
    words = c.coq_util.get_words(lemma)
    return set(
        ensure_not_none(re.match(IDENTIFIER_REGEX, word)).group(0)
        for word in words
        if re.match(IDENTIFIER_REGEX, word) and word not in NON_IDENTIFIERS
    )


IGNORE_LINE_REGEX = r"(^For|^Arguments|^Argument scope|^Expanded type for implicit arguments|^.*function_scope]\s*$|^.*type_scope]\s*$|^.* _]\s*$)"

MATCH_INDUCTIVE_REGEX = r"Inductive\s+([a-zA-Z_][a-zA-Z0-9_']*)\s+:"
INDUCTIVE_CONSTRUCTOR_REGEX = r"(?::=|\|)\s+([a-zA-Z_][a-zA-Z0-9_']*)"

MATCH_RECORD_REGEX = r"Record\s([a-zA-Z_][a-zA-Z0-9_']*)"
RECORD_ITEM_REGEX = r"(?:{|;)\s+([a-zA-Z_][a-zA-Z0-9_']*)\s+:"


def parse_identifiers_in_definition(definition: str) -> Set[str]:
    lines = definition.split("\n")
    lines_to_check = [line for line in lines if (not re.match(IGNORE_LINE_REGEX, line))]

    identifiers_to_ignore = set()

    if re.match(MATCH_INDUCTIVE_REGEX, definition):
        identifiers_to_ignore = set(re.findall(INDUCTIVE_CONSTRUCTOR_REGEX, definition))
    elif re.match(MATCH_RECORD_REGEX, definition):
        identifiers_to_ignore = set(re.findall(RECORD_ITEM_REGEX, definition))

    matches: List[List[str]] = [
        re.findall(IDENTIFIER_REGEX, line) for line in lines_to_check
    ]
    flat_matches = [
        match
        for line_matches in matches
        for match in line_matches
        if match is not None
        and len(match) > 0
        and match not in NON_IDENTIFIERS
        and match not in identifiers_to_ignore
    ]

    return set(match for match in flat_matches if match is not None)


def remove_unnecessary_lines_from_definition(definition: str) -> str:
    lines = definition.split("\n")
    ans = "\n".join(
        [line for line in lines if (not re.match(IGNORE_LINE_REGEX, line))]
    ).strip()
    return ans


def kill_non_tactic_commands(code: str) -> str:
    commands = c.coq_util.read_commands(code)
    lemmas = code_lemmas(code)

    def select_lemma(lemma: str) -> List[str]:
        nonlocal commands
        result = []
        in_lemma = False
        for command in commands:
            command_lemmas = c.coq_util.lemmas_defined_by_stmt(command)
            simplified_command = command

            if len(command_lemmas) > 0:
                if command_lemmas[0] == lemma:
                    in_lemma = True
                    result.append(command)
                continue

            if simplified_command in ["Qed.", "Admitted.", "Abort."]:
                if in_lemma:
                    result.append(command)
                    return result
                continue

            if in_lemma:
                result.append(command)
        return result

    if len(lemmas) > 0:
        lemma = lemmas[-1]
        commands = select_lemma(lemma)

    result = ""
    for command in commands:
        command_lemmas = c.coq_util.lemmas_defined_by_stmt(command)
        simplified_command = c.coq_util.kill_comments(command).strip()

        if (
            len(command_lemmas) > 0
            or simplified_command in ["Proof."]
            or simplified_command in ["Qed.", "Admitted.", "Abort."]
        ):
            continue

        result += command
    return result.strip()


def proof_context_eq(
    proof_context: t.Union[c.contexts.ProofContext, None],
    other_proof_context: t.Union[c.contexts.ProofContext, None],
) -> bool:
    if proof_context == other_proof_context:
        return True

    if proof_context is None or other_proof_context is None:
        return False

    return (
        goals_match(proof_context.fg_goals, other_proof_context.fg_goals)
        and goals_match(proof_context.bg_goals, other_proof_context.bg_goals)
        and goals_match(proof_context.all_goals, other_proof_context.all_goals)
    )


def debug_proof_context_to_str(proof_context: Union[c.contexts.ProofContext, None]) -> str:
    if proof_context is None:
        return "No proof context."

    if len(proof_context.fg_goals) > 0:
        return obligation_to_str(proof_context.fg_goals[0])
    return "Proof finished." if len(proof_context.all_goals) == 0 else "No focused goal."


def proof_context_to_str(proof_context: Union[c.contexts.ProofContext, None]) -> str:
    if proof_context is None:
        return "No proof context."

    if len(proof_context.fg_goals) > 0:
        return obligation_to_str(proof_context.fg_goals[0])
    return "Proof finished."


def obligation_to_str(obligation: c.contexts.Obligation) -> str:
    return "\n".join(list(obligation.hypotheses) + ["\n---\n", obligation.goal])


def kill_comments(string: str) -> str:
    result = ""
    depth = 0
    in_quote = False
    for i in range(len(string)):
        if in_quote:
            if depth == 0:
                result += string[i]
            if string[i] == '"' and string[i - 1] != "\\":
                in_quote = False
        else:
            if string[i : i + 2] == "(*":
                depth += 1
            if depth == 0:
                result += string[i]
            if string[i - 1 : i + 1] == "*)" and depth > 0:
                depth -= 1
            if string[i] == '"' and string[i - 1] != "\\":
                in_quote = True
    return result


def normalize_whitespace(proposition: str) -> str:
    proposition = proposition.strip()
    proposition = proposition.replace("\n", "")
    proposition = re.sub(r"\s+", " ", proposition)
    return proposition


def normalize(code: str) -> str:
    commands = [command for command, line in read_commands(code)]
    commands = [kill_comments(command).strip() for command in commands]
    commands = [command for command in commands if command != ""]
    return "\n".join(commands)


def read_commands(
    contents: str, max_commands: Optional[int] = None
) -> List[Tuple[str, int]]:
    result: List[Tuple[str, int]] = []
    cur_command = ""
    comment_depth = 0
    in_quote = False
    curPos = 0
    line_number = 1

    def search_pat(pat: Pattern) -> Tuple[Optional[Match], int]:
        match = pat.search(contents, curPos)
        return match, match.end() if match else len(contents) + 1

    def append_to_result():
        nonlocal cur_command, line_number
        result.append((cur_command, line_number))
        line_number += cur_command.count("\n")
        cur_command = ""

    while curPos < len(contents) and (
        max_commands is None or len(result) < max_commands
    ):
        _, next_quote = search_pat(re.compile(r"\""))
        _, next_open_comment = search_pat(re.compile(r"\(\*"))
        _, next_close_comment = search_pat(re.compile(r"\*\)"))
        _, next_bracket = search_pat(re.compile(r"[\{\}]"))
        next_bullet_match, next_bullet = search_pat(
            re.compile(r"[\+\-\*]+(?![\)\+\-\*])\s*")
        )
        _, next_period = search_pat(re.compile(r"(?<!\.)\.($|\s)|\.\.\.($|\s)"))
        nextPos = min(
            next_quote,
            next_open_comment,
            next_close_comment,
            next_bracket,
            next_bullet,
            next_period,
        )
        assert curPos < nextPos

        next_chunk = contents[curPos:nextPos]
        cur_command += next_chunk

        if nextPos == next_quote:
            if comment_depth == 0:
                in_quote = not in_quote
        elif nextPos == next_open_comment:
            if not in_quote:
                comment_depth += 1
        elif nextPos == next_close_comment:
            if not in_quote and comment_depth > 0:
                comment_depth -= 1
        elif nextPos == next_bracket:
            if (
                not in_quote
                and comment_depth == 0
                and re.match(r"\s*(?:\d+\s*:)?\s*$", kill_comments(cur_command[:-1]))
            ):
                append_to_result()
        elif nextPos == next_bullet:
            assert next_bullet_match
            match_length = next_bullet_match.end() - next_bullet_match.start()
            if (
                not in_quote
                and comment_depth == 0
                and re.match(r"\s*$", kill_comments(cur_command[:-match_length]))
            ):
                append_to_result()
            assert next_bullet_match.end() >= nextPos
        elif nextPos == next_period:
            if not in_quote and comment_depth == 0:
                append_to_result()

        curPos = nextPos

    assert kill_comments(cur_command).strip() == "", (
        "Couldn't parse command list! Are you sure you didn't forget an ending period?"
        + (contents if len(contents) < 64 else "[too long to print]")
    )
    return result


DEFINITION_REGEX = r"^(\*\*\*\s+\[)?([a-zA-Z_][a-zA-Z0-9_', ]*)\s*:\s*([^]]*)(\])?"


@dataclass
class Definition:
    name: str
    value: str

    @staticmethod
    def parse_hypotheses(hypotheses: List[str]) -> List["Definition"]:
        defs_or_none = [Definition.parse(hypothesis) for hypothesis in hypotheses]
        return [definition for definition in defs_or_none if definition is not None]

    @staticmethod
    def parse(definition_str: str) -> Optional["Definition"]:
        match = re.match(DEFINITION_REGEX, definition_str)
        if match is None:
            return None

        name = match.group(2).strip()
        value = match.group(3).strip()
        return Definition(name, value)

    @property
    def name_identifiers(self) -> Set[str]:
        return set(item.strip() for item in self.name.split(","))

    def matches(self, other: "Definition") -> bool:
        self_identifiers = self.name_identifiers
        other_identifiers = other.name_identifiers

        smaller_set = (
            self_identifiers
            if len(self_identifiers) < len(other_identifiers)
            else other_identifiers
        )
        larger_set = (
            self_identifiers
            if len(self_identifiers) >= len(other_identifiers)
            else other_identifiers
        )

        return (
            smaller_set.issubset(larger_set)
            and self.value.strip() == other.value.strip()
        )


def is_redundant(o_prime: c.contexts.Obligation, o: c.contexts.Obligation) -> bool:
    return o_prime.goal == o.goal and all(
        hypothesis in o.hypotheses for hypothesis in o_prime.hypotheses
    )


def goals_match(
    initial_goals: t.List[c.contexts.Obligation],
    current_goals: t.List[c.contexts.Obligation],
) -> bool:
    for goal in current_goals:
        if goal not in initial_goals:
            return False

    return True


def non_fg_goals_match(
    initial_proof_context: c.contexts.ProofContext,
    proof_context: c.contexts.ProofContext,
    ignore_given_up_goals: bool = False,
) -> bool:
    if len(proof_context.bg_goals) != len(initial_proof_context.bg_goals):
        return False
    for bg_goal in proof_context.bg_goals:
        if bg_goal not in initial_proof_context.bg_goals:
            return False

    if len(proof_context.shelved_goals) != len(initial_proof_context.shelved_goals):
        return False
    for shelved_goal in proof_context.shelved_goals:
        if shelved_goal not in initial_proof_context.shelved_goals:
            return False

    if ignore_given_up_goals:
        return True

    if len(proof_context.given_up_goals) != len(initial_proof_context.given_up_goals):
        return False
    for given_up_goal in proof_context.given_up_goals:
        if given_up_goal not in initial_proof_context.given_up_goals:
            return False

    return True


def is_initial_goal_proven(
    initial_proof_context: c.contexts.ProofContext,
    current_proof_context: t.Optional[c.contexts.ProofContext],
    error: t.Optional[CoqError],
    ignore_given_up_goals: bool = False,
) -> bool:
    if len(initial_proof_context.fg_goals) != 1:
        LOGGER.warn(
            "initial_proof_context has multiple fg_goals",
            extra={
                "initial_proof_context": initial_proof_context,
                "num_fg_goals": len(initial_proof_context.fg_goals),
            },
        )
        return False

    return (
        current_proof_context is not None
        and (len(current_proof_context.fg_goals) == 0)
        and (
            non_fg_goals_match(
                initial_proof_context, current_proof_context, ignore_given_up_goals
            )
        )
        and (error is None or error.is_attempt_to_save_incomplete_proof)
    )


def is_initial_goal_proven_multiple_fg_goals(
    initial_proof_context: c.contexts.ProofContext,
    current_proof_context: t.Optional[c.contexts.ProofContext],
    error: t.Optional[CoqError],
    ignore_given_up_goals: bool = False,
) -> bool:
    return (
        current_proof_context is not None
        and (
            len(current_proof_context.fg_goals)
            == (len(initial_proof_context.fg_goals) - 1)
        )
        and (
            goals_match(initial_proof_context.fg_goals, current_proof_context.fg_goals)
        )
        and (
            non_fg_goals_match(
                initial_proof_context, current_proof_context, ignore_given_up_goals
            )
        )
        and (error is None or error.is_attempt_to_save_incomplete_proof)
    )


def additional_bg_goals(
    initial_proof_context: c.contexts.ProofContext,
    current_proof_context: t.Optional[c.contexts.ProofContext],
) -> t.List[c.contexts.Obligation]:
    if current_proof_context is None:
        return []
    return [
        bg_goal
        for bg_goal in current_proof_context.bg_goals
        if bg_goal not in initial_proof_context.bg_goals
    ]


SECTION_REGEX = re.compile(r"Section\s+(\w+)")
END_SECTION_REGEX = re.compile(r"End\s+(\w+)")
LEMMA_TOKENS = [
    "Theorem",
    "Lemma",
    "Fact",
    "Remark",
    "Corollary",
    "Proposition",
    "Property",
]
LEMMA_REGEX = re.compile(
    r"(" + "|".join(LEMMA_TOKENS) + r")\s+(\w+)\s*(\{\w+\})?\s*:([\s\S]*)\."
)


def get_lemmas_from_commands(
    project_name: str,
    file_name: str,
    coq_version: CoqVersion,
    commands: List[Tuple[str, int]],
    debug=True,
):
    section_names: List[str] = []
    lemmas: List[LemmaLocation] = []
    lemma_commands: List[str] = []
    in_proof = False
    for command, line in commands:
        if debug:
            print(f"processing command: {command}")

        section_match = SECTION_REGEX.match(command)
        if section_match is not None:
            if debug:
                print("section match")
            section_name = section_match.group(1)
            section_names.append(section_name)
            continue

        end_section_match = END_SECTION_REGEX.match(command)
        if end_section_match is not None:
            if debug:
                print("end section match")
            section_name = end_section_match.group(1)
            if len(section_names) > 0 and section_name == section_names[-1]:
                section_names.pop()
            else:
                print(
                    f"warning: ending a section that wasn't started: {section_name}. section_names: {section_names}"
                )
            continue

        try:
            lemma_name = c.coq_util.lemma_name_from_statement(command)
            if lemma_name.strip() == "":
                continue
            if not any(token in command for token in LEMMA_TOKENS):
                continue
            lemma_location = LemmaLocation(
                project_name=project_name,
                file_name=file_name,
                lemma_name=lemma_name,
                section_names=section_names.copy(),
                coq_version=coq_version,
            )
            lemmas.append(lemma_location)
            lemma_commands.append(command)
        except Exception:
            pass

        if command == "Proof.":
            in_proof = True

        if in_proof and (
            command == "Admitted." or command == "Abort." or command == "Defined."
        ):
            if debug:
                print("admitted or abort")
            lemmas.pop()
            lemma_commands.pop()

        if (
            command == "Qed."
            or command == "Admitted."
            or command == "Abort."
            or command == "Proof."
        ):
            in_proof = False
    return lemmas, lemma_commands
