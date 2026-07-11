from dataclasses import dataclass
from sexpdata import Symbol
import typing as t
import re
import os

SexpArray = t.Union[str, int, Symbol, t.List["SexpArray"]]


HAMMER_RECONSTRUCTION_REGEX = re.compile(r"^Replace the hammer tactic with:\s+(.*)$")
SRUN_REGEX = re.compile(r"^(srun) ([a-zA-Z0-9]+) (.*)$")


def _serapi_diag_enabled() -> bool:
    return os.environ.get("COQ_SERAPI_DIAG", "").strip() not in ("", "0", "false", "False")


def walk_and_make_symbols_string(sexp: SexpArray) -> SexpArray:
    if isinstance(sexp, list):
        return [walk_and_make_symbols_string(x) for x in sexp]
    if isinstance(sexp, Symbol):
        return str(sexp)
    return sexp


def extract_strings_from_sexp(sexp: SexpArray) -> t.List[str]:

    sexp = walk_and_make_symbols_string(sexp)
    out: t.List[str] = []

    def rec(x: SexpArray):
        if isinstance(x, str):
            if x.strip() != "":
                out.append(x)
            return
        if isinstance(x, list):
            for y in x:
                rec(y)
            return


    rec(sexp)

    seen = set()
    deduped: t.List[str] = []
    for s in out:
        if s not in seen:
            seen.add(s)
            deduped.append(s)
    return deduped


def _find_first_kv(sexp: SexpArray, key: str) -> t.Optional[SexpArray]:
    sexp = walk_and_make_symbols_string(sexp)

    def rec(x: SexpArray) -> t.Optional[SexpArray]:
        if isinstance(x, list):

            if len(x) == 2 and isinstance(x[0], str) and x[0] == key:
                return x[1]
            for y in x:
                hit = rec(y)
                if hit is not None:
                    return hit
        return None

    return rec(sexp)


@dataclass(frozen=True)
class FeedbackMessage:
    doc_id: int
    span_id: int
    route: int
    level: str
    message: str

    def hammer_reconstruction_tactic(self) -> t.Optional[str]:
        match = HAMMER_RECONSTRUCTION_REGEX.match(self.message)
        if not match:
            return None
        ans = match.group(1).strip()
        if not ans.endswith("."):
            ans += "."

        match = SRUN_REGEX.match(ans)
        if match is not None:
            ans = f"{match.group(1)} ({match.group(2)}) {match.group(3)}"
        return ans

    @staticmethod
    def from_sexp_array(sexp: SexpArray) -> t.Optional["FeedbackMessage"]:

        sexp = walk_and_make_symbols_string(sexp)
        try:
            assert isinstance(sexp, list)
            assert len(sexp) == 2
            assert sexp[0] == "Feedback"

            body = sexp[1]
            assert isinstance(body, list)
            assert len(body) == 4

            doc_id_pair = body[0]
            span_id_pair = body[1]
            route_pair = body[2]
            contents_pair = body[3]

            assert isinstance(doc_id_pair, list) and len(doc_id_pair) == 2
            assert doc_id_pair[0] == "doc_id" and isinstance(doc_id_pair[1], int)
            doc_id = doc_id_pair[1]

            assert isinstance(span_id_pair, list) and len(span_id_pair) == 2
            assert span_id_pair[0] == "span_id" and isinstance(span_id_pair[1], int)
            span_id = span_id_pair[1]

            assert isinstance(route_pair, list) and len(route_pair) == 2
            assert route_pair[0] == "route" and isinstance(route_pair[1], int)
            route = route_pair[1]

            assert isinstance(contents_pair, list) and len(contents_pair) == 2
            assert contents_pair[0] == "contents" and isinstance(contents_pair[1], list)

            contents = contents_pair[1]
            assert isinstance(contents, list)
            assert len(contents) >= 1


            assert contents[0] == "Message"
            message_str = _find_first_kv(contents, "str")
            assert isinstance(message_str, str)
            level = _find_first_kv(contents, "level")
            level_str = str(level) if level is not None else "Info"

            return FeedbackMessage(
                doc_id=doc_id,
                span_id=span_id,
                route=route,
                level=level_str,
                message=message_str,
            )
        except AssertionError:
            if not _serapi_diag_enabled():
                return None


            strings = extract_strings_from_sexp(sexp)
            if not strings:
                return None
            msg = "\n".join(strings)
            return FeedbackMessage(
                doc_id=-1,
                span_id=-1,
                route=-1,
                level="Unknown",
                message=msg,
            )
