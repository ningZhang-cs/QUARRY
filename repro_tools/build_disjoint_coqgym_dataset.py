#!/usr/bin/env python3


from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from pathlib import Path
import pickle
import random
import re
import sys
import typing as t

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.coq_runtime import base_verification_commands, hammer_import_commands
from src.coq_serapy_util import Coq, CoqError, LemmaLocation, read_commands, kill_comments
from src.dataset.dataset import Example

_DECL_RE = re.compile(
    r"^\s*(Lemma|Theorem|Corollary|Proposition)\s+([A-Za-z_][A-Za-z0-9_']*)\b",
    flags=re.DOTALL,
)
_SECTION_RE = re.compile(r"^\s*Section\s+([A-Za-z_][A-Za-z0-9_']*)\s*\.\s*$")
_MODULE_OPEN_RE = re.compile(r"^\s*Module(?:\s+Type)?\s+([A-Za-z_][A-Za-z0-9_']*)\b")
_END_RE = re.compile(r"^\s*End\s+([A-Za-z_][A-Za-z0-9_']*)\s*\.\s*$")


def load_forbidden_projects() -> t.Set[str]:
    forbidden: t.Set[str] = set()
    test_json = REPO_ROOT / "src/dataset/coqgym_test_set.json"
    if test_json.exists():
        for row in json.loads(test_json.read_text(encoding="utf-8")):
            forbidden.add(str(row["project_name"]))
    for pkl_name in ("COQGYM_TEST_SAMPLED_DATASET.pkl", "COQGYM_DEV_SAMPLED_DATASET.pkl"):
        p = REPO_ROOT / "data" / pkl_name
        if p.exists():
            try:
                ds = pickle.load(open(p, "rb"))
                for ex in ds:
                    forbidden.add(ex.location.project_name.split("/")[-1])
            except Exception:
                pass
    return forbidden


def _count_proof_tactics(proof_cmds: t.List[str]) -> int:
    ignore = {"Proof.", "Qed.", "Defined.", "Admitted.", "Abort.", "{", "}"}
    cnt = 0
    for c in proof_cmds:
        s = c.strip()
        if not s or s in ignore or re.fullmatch(r"[\+\-\*]+", s):
            continue
        cnt += 1
    return cnt


def extract_examples_from_project(
    coqgym_projects_root: Path,
    proj_name: str,
    *,
    coq_version: str,
    min_tactics: int,
    max_tactics: int,
) -> t.List[Example]:
    proj_dir = coqgym_projects_root / proj_name
    if not proj_dir.is_dir():
        return []

    examples: t.List[Example] = []
    for vf in sorted(proj_dir.rglob("*.v")):
        rel_file = vf.relative_to(proj_dir).as_posix()

        if not vf.with_suffix(".vo").exists():
            continue
        try:
            text = vf.read_text(encoding="utf-8", errors="ignore")
            cmds = [kill_comments(cmd).strip() for cmd, _ln in read_commands(text) if kill_comments(cmd).strip()]
        except Exception:
            continue


        sections: t.List[str] = []
        modules: t.List[str] = []
        seen_names_in_scope: t.Dict[t.Tuple[str, ...], t.Dict[str, int]] = {}


        tmp_sec: t.List[str] = []
        tmp_mod: t.List[str] = []
        for cmd in cmds:
            s = cmd.strip()
            if m := _SECTION_RE.match(s):
                tmp_sec.append(m.group(1))
                continue
            if m := _MODULE_OPEN_RE.match(s):
                if ":=" not in s and "<:" not in s:
                    tmp_mod.append(m.group(1))
                continue
            if m := _END_RE.match(s):
                nm = m.group(1)
                if tmp_sec and tmp_sec[-1] == nm:
                    tmp_sec.pop()
                elif tmp_mod and tmp_mod[-1] == nm:
                    tmp_mod.pop()
                continue
            if not tmp_mod:
                if m := _DECL_RE.match(s):
                    sc_key = tuple(tmp_sec)
                    seen_names_in_scope.setdefault(sc_key, {})
                    seen_names_in_scope[sc_key][m.group(2)] = (
                        seen_names_in_scope[sc_key].get(m.group(2), 0) + 1
                    )

        i = 0
        while i < len(cmds):
            s = cmds[i].strip()
            if m := _SECTION_RE.match(s):
                sections.append(m.group(1))
                i += 1
                continue
            if m := _MODULE_OPEN_RE.match(s):
                if ":=" not in s and "<:" not in s:
                    modules.append(m.group(1))
                i += 1
                continue
            if m := _END_RE.match(s):
                nm = m.group(1)
                if sections and sections[-1] == nm:
                    sections.pop()
                elif modules and modules[-1] == nm:
                    modules.pop()
                i += 1
                continue

            if not modules and (m := _DECL_RE.match(s)):
                lemma_name = m.group(2)

                if seen_names_in_scope.get(tuple(sections), {}).get(lemma_name, 0) != 1:
                    i += 1
                    continue
                if len(s) > 1200 or ":=" in s:
                    i += 1
                    continue

                j = i + 1
                if j < len(cmds) and cmds[j].strip().startswith("Proof"):
                    proof_cmds = [cmds[j].strip()]
                    j += 1
                    closed_ok = False
                    while j < len(cmds):
                        c = cmds[j].strip()
                        proof_cmds.append(c)
                        if c == "Qed.":
                            closed_ok = True
                            break
                        if c in ("Admitted.", "Abort.", "Defined.") or _DECL_RE.match(c):
                            break
                        j += 1
                    if closed_ok:
                        ntac = _count_proof_tactics(proof_cmds)
                        if min_tactics <= ntac <= max_tactics:
                            loc = LemmaLocation(
                                project_name=f"CoqGym/coq_projects/{proj_name}",
                                file_name=rel_file,
                                lemma_name=lemma_name,
                                section_names=list(sections),
                                coq_version=coq_version,
                            )
                            examples.append(
                                Example(
                                    location=loc,
                                    proposition_command=s,
                                    gold_standard_proof="\n".join(proof_cmds),
                                )
                            )
                    i = j + 1
                    continue
            i += 1
    return examples


def _probe_single_example(
    payload: t.Tuple[Example, bool, int]
) -> t.Tuple[Example, str]:

    ex, filter_hammer_solved, hammer_timeout = payload
    coq = None
    try:
        coq = Coq(lemma_location=ex.location, proposition_command=ex.proposition_command)
        stmt = ex.proposition_command.strip()
        if not stmt.endswith("."):
            stmt += "."


        setup_cmds = list(base_verification_commands())
        if filter_hammer_solved:
            setup_cmds.extend(hammer_import_commands())
            setup_cmds.append(f"Set Hammer ATPLimit {hammer_timeout}.")
        check_script = "\n".join(setup_cmds + [stmt, "Proof.", "repeat intro.", "Abort."])
        for _cmd, _ln, ctx in coq.run_code_iter(check_script):
            if isinstance(ctx, CoqError):
                return ex, f"intro_err:{str(getattr(ctx, 'message', ctx))[:80]}"


        if filter_hammer_solved:
            hammer_script = "\n".join(setup_cmds + [stmt, "Proof.", "hammer.", "Qed."])
            hammer_failed = False
            try:
                for _cmd, _ln, ctx in coq.run_code_iter(hammer_script):
                    if isinstance(ctx, CoqError):
                        msg = str(getattr(ctx, "message", ctx))
                        if "reference hammer was not found" in msg.lower():
                            return ex, f"hammer_env_err:{msg[:80]}"
                        hammer_failed = True
                        break
            except Exception:
                hammer_failed = True
            if not hammer_failed:
                return ex, "hammer_solved"

        return ex, "keep"
    except Exception as e:
        return ex, f"exc:{type(e).__name__}:{str(e)[:80]}"
    finally:
        if coq is not None:
            try:
                coq.teardown()
            except Exception:
                pass

def main() -> None:
    parser = argparse.ArgumentParser(description="Build disjoint CoqGym dataset .pkl")
    parser.add_argument(
        "--projects",
        default="ails,constructive-geometry,cours-de-coq,domain-theory,euler-formula,group-theory,idxassoc,izf,lambda,param-pi,pocklington,regexp,rsa,search-trees,shuffle,tarski-geometry",
        help="Comma-separated CoqGym project names",
    )
    parser.add_argument("--out-pkl", default="repro_tools/data/coqgym_train_200.pkl", help="Output .pkl path")
    parser.add_argument("--coq-version", default="8.11")
    parser.add_argument("--min-tactics", type=int, default=4)
    parser.add_argument("--max-tactics", type=int, default=30)
    parser.add_argument("--max-per-project", type=int, default=20)
    parser.add_argument("--target-total", type=int, default=200)
    parser.add_argument("--filter-hammer-solved", action="store_true")
    parser.add_argument("--hammer-timeout", type=int, default=15)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    forbidden = load_forbidden_projects()
    requested = [p.strip() for p in args.projects.split(",") if p.strip()]
    overlap = set(requested) & forbidden
    if overlap:
        raise SystemExit(f"ERROR: Requested projects overlap with CoqGym dev/test sets: {sorted(overlap)}")

    coqgym_root = REPO_ROOT / "coq-projects/CoqGym/coq_projects"
    rng = random.Random(args.seed)

    pool: t.List[Example] = []
    for proj in requested:
        exs = extract_examples_from_project(
            coqgym_root,
            proj,
            coq_version=args.coq_version,
            min_tactics=args.min_tactics,
            max_tactics=args.max_tactics,
        )
        rng.shuffle(exs)

        take = min(len(exs), int(args.max_per_project * 2.5))
        print(f"[scan] {proj:28s}: extracted={len(exs):4d}, probing={take:3d}", flush=True)
        pool.extend(exs[:take])

    print(f"[probe] probing {len(pool)} candidate lemmas across {args.workers} workers...", flush=True)
    kept_by_proj: t.Dict[str, t.List[Example]] = {p: [] for p in requested}
    status_counts: t.Dict[str, int] = {}

    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        futs = [
            executor.submit(_probe_single_example, (ex, args.filter_hammer_solved, args.hammer_timeout))
            for ex in pool
        ]
        for fut in as_completed(futs):
            ex, st = fut.result()
            key = st.split(":")[0]
            status_counts[key] = status_counts.get(key, 0) + 1
            if st == "keep":
                pname = ex.location.project_name.split("/")[-1]
                kept_by_proj.setdefault(pname, []).append(ex)

    print(f"[probe] status summary: {json.dumps(status_counts, sort_keys=True)}", flush=True)


    selected: t.List[Example] = []
    for pname in kept_by_proj:
        rng.shuffle(kept_by_proj[pname])
        kept_by_proj[pname] = kept_by_proj[pname][: args.max_per_project]
        print(f"  kept {pname:28s}: {len(kept_by_proj[pname])}", flush=True)

    cursors = {p: 0 for p in requested}
    while len(selected) < args.target_total:
        progressed = False
        for p in requested:
            lst = kept_by_proj.get(p) or []
            if cursors[p] < len(lst):
                selected.append(lst[cursors[p]])
                cursors[p] += 1
                progressed = True
                if len(selected) >= args.target_total:
                    break
        if not progressed:
            break

    out_path = Path(args.out_pkl).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as f:
        pickle.dump(selected, f)

    meta_path = out_path.with_suffix(".meta.json")
    proj_counts: t.Dict[str, int] = {}
    for ex in selected:
        pn = ex.location.project_name.split("/")[-1]
        proj_counts[pn] = proj_counts.get(pn, 0) + 1
    meta_path.write_text(
        json.dumps(
            {
                "out_pkl": str(out_path),
                "total": len(selected),
                "coq_version": args.coq_version,
                "filter_hammer_solved": args.filter_hammer_solved,
                "probe_status_counts": status_counts,
                "project_counts": proj_counts,
                "examples": [ex.name for ex in selected],
            },
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    print(f"\nWrote {len(selected)} examples to {out_path} (projects: {proj_counts})", flush=True)


if __name__ == "__main__":
    main()
