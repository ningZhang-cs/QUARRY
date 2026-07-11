import os
import typing as t

import coq_serapy as c


def _flag_enabled(name: str) -> bool:
    val = os.environ.get(name, "").strip()
    if val in ("", "0", "false", "False"):

        if name == "COQ_SERAPI_TOLERATE_ACK":
            diag = os.environ.get("COQ_SERAPI_DIAG", "").strip()
            if diag not in ("", "0", "false", "False"):
                return True
        return False
    return True


def maybe_patch_tolerate_spurious_ack(backend: t.Any) -> None:


    if not _flag_enabled("COQ_SERAPI_TOLERATE_ACK"):
        return


    if not isinstance(backend, c.serapi_backend.CoqSeraPyInstance):
        return

    if getattr(backend, "__patched_tolerate_ack", False):
        return

    orig_get_completed = backend._get_completed
    orig_get_ack = backend._get_ack

    def _dump_msg(x: t.Any) -> str:

        try:
            return c.serapi_backend.dumps(x)
        except Exception:
            return repr(x)

    def _head_str(x: t.Any) -> str:

        try:
            return str(x)
        except Exception:
            return repr(x)

    def patched_get_completed() -> None:


        max_drains = 2000
        drains = 0
        while True:
            drains += 1
            if drains > max_drains:
                raise c.coq_backend.CoqAnomaly(
                    f"Exceeded max drains ({max_drains}) while waiting for Completed"
                )

            msg = backend._get_message()
            norm = c.serapi_backend.normalizeMessage(msg)


            if (
                isinstance(norm, list)
                and len(norm) == 3
                and _head_str(norm[0]) == "Answer"
                and _head_str(norm[2]) == "Completed"
            ):
                return


            if (
                isinstance(norm, list)
                and len(norm) == 3
                and _head_str(norm[0]) == "Answer"
                and _head_str(norm[2]) == "Ack"
            ):
                continue


            if isinstance(norm, list) and len(norm) > 0 and _head_str(norm[0]) == "Feedback":
                continue


            if (
                isinstance(norm, list)
                and len(norm) >= 3
                and _head_str(norm[0]) == "Answer"
                and isinstance(norm[2], list)
                and len(norm[2]) > 0
                and _head_str(norm[2][0]) == "CoqExn"
            ):
                raise c.coq_backend.CompletedError(msg)

            if isinstance(norm, list) and len(norm) >= 3 and _head_str(norm[0]) == "Answer":
                continue


            raise c.coq_backend.CompletedError(msg)

    def patched_get_ack() -> None:


        max_drains = 2000
        drains = 0
        while True:
            drains += 1
            if drains > max_drains:
                raise c.coq_backend.AckError(
                    f"Exceeded max drains ({max_drains}) while waiting for Ack"
                )

            msg = backend._get_message()
            norm = c.serapi_backend.normalizeMessage(msg)

            if (
                isinstance(norm, list)
                and len(norm) == 3
                and _head_str(norm[0]) == "Answer"
                and _head_str(norm[2]) == "Ack"
            ):
                return

            if isinstance(norm, list) and len(norm) > 0 and _head_str(norm[0]) == "Feedback":
                continue

            if (
                isinstance(norm, list)
                and len(norm) == 3
                and _head_str(norm[0]) == "Answer"
                and _head_str(norm[2]) == "Completed"
            ):
                continue

            if (
                isinstance(norm, list)
                and len(norm) >= 3
                and _head_str(norm[0]) == "Answer"
                and isinstance(norm[2], list)
                and len(norm[2]) > 0
                and _head_str(norm[2][0]) == "CoqExn"
            ):
                raise c.coq_backend.AckError(_dump_msg(msg))


            if isinstance(norm, list) and len(norm) >= 3 and _head_str(norm[0]) == "Answer":
                continue

            raise c.coq_backend.AckError(_dump_msg(msg))

    backend._get_completed = patched_get_completed
    backend._get_ack = patched_get_ack
    backend.__patched_tolerate_ack = True
    backend.__orig_get_completed = orig_get_completed
    backend.__orig_get_ack = orig_get_ack


def maybe_patch_skip_feedback_before_answer(backend: t.Any) -> None:


    if os.environ.get("COQ_SERAPI_SKIP_FEEDBACK_BEFORE_ANSWER", "1").strip() in (
        "0",
        "false",
        "False",
    ):
        return

    if not isinstance(backend, c.serapi_backend.CoqSeraPyInstance):
        return

    if getattr(backend, "__patched_skip_fb_before_answer", False):
        return

    orig_ask_text = backend._ask_text

    def patched_ask_text(cmd: str, complete: bool = True):
        assert backend.message_queue.empty(), backend.messages
        backend._send_acked(cmd)


        msg = backend._get_message_text(complete=False)
        while isinstance(msg, str) and msg.startswith("(Feedback"):
            msg = backend._get_message_text(complete=False)

        if complete:
            backend._get_completed()
        return msg

    backend._ask_text = patched_ask_text
    backend.__patched_skip_fb_before_answer = True
    backend.__orig_ask_text = orig_ask_text
