#!/usr/bin/env python3

from __future__ import annotations
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from pathlib import Path
import pickle
import re
import subprocess
import sys
import time


def _run_one(args_tuple):
    (
        idx,
        total,
        dataset_pkl,
        trace_dir,
        model,
        rollout,
        hammer_timeout,
        max_min,
        force_nonempty,
        sel_d2,
        d2_roll,
        run_id,
    ) = args_tuple
    cmd = [
        sys.executable,
        "repro_tools/collect_dense_trace.py",
        "--dataset-pkl",
        dataset_pkl,
        "--trace-dir",
        trace_dir,
        "--model",
        model,
        "--rollout",
        str(rollout),
        "--hammer-timeout",
        str(hammer_timeout),
        "--offset",
        str(idx),
        "--max-examples",
        "1",
        "--max-minutes-per-example",
        str(max_min),
        "--run-id",
        run_id,
        "--resume",
    ]
    if force_nonempty:
        cmd.append("--force-nonempty-decomp")
    if sel_d2:
        cmd.extend(["--selective-depth2", "--depth2-rollout", str(d2_roll)])
    t0 = time.monotonic()
    p = subprocess.run(cmd, capture_output=True, text=True)
    dt = time.monotonic() - t0
    return idx, p.returncode, dt, p.stdout[-400:], p.stderr[-300:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset-pkl", default="repro_tools/data/coqgym_train_200.pkl")
    ap.add_argument("--trace-dir", default="repro_tools/traces/coqgym_train_200_dense")
    ap.add_argument("--model", default="openai/gpt-5.2")
    ap.add_argument("--rollout", type=int, default=8)
    ap.add_argument("--hammer-timeout", type=int, default=30)
    ap.add_argument("--max-examples", type=int, default=0)
    ap.add_argument("--max-minutes-per-example", type=float, default=6.0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--force-nonempty-decomp", action="store_true")
    ap.add_argument("--selective-depth2", action="store_true")
    ap.add_argument("--depth2-rollout", type=int, default=4)
    ap.add_argument("--run-id", default="coqgym_train_200_dense")
    args = ap.parse_args()

    ds = pickle.load(open(args.dataset_pkl, "rb"))
    n = min(len(ds), args.max_examples) if args.max_examples > 0 else len(ds)
    trace_root = Path(args.trace_dir).expanduser().resolve()
    trace_root.mkdir(parents=True, exist_ok=True)

    tasks = [
        (
            i,
            n,
            args.dataset_pkl,
            str(trace_root),
            args.model,
            args.rollout,
            args.hammer_timeout,
            args.max_minutes_per_example,
            args.force_nonempty_decomp,
            args.selective_depth2,
            args.depth2_rollout,
            args.run_id,
        )
        for i in range(n)
    ]

    print(f"[parallel] launching {n} examples with {args.workers} workers -> {trace_root}", flush=True)
    done = 0
    usable = 0
    tot_w = 0
    tot_l = 0
    tot_memo = 0
    tot_ff = 0
    tot_sub = 0
    tot_req = 0

    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(_run_one, t): t[0] for t in tasks}
        for fut in as_completed(futs):
            idx, rc, dt, out_tail, err_tail = fut.result()
            done += 1
            ex = ds[idx]
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", ex.name)
            df = trace_root / safe / "done.json"
            info = {}
            if df.exists():
                try:
                    info = json.loads(df.read_text(encoding="utf-8"))
                except Exception:
                    pass
            if info.get("pairwise_usable"):
                usable += 1
            uniq = info.get("unique_nonempty_candidates", "?")
            w = info.get("winners", 0)
            l = info.get("losers", 0)
            memo = info.get("memo_hits", 0)
            ff = info.get("fail_fast_skips", 0)
            sub = info.get("unique_sublemmas_tested", 0)
            req = info.get("llm_requests", 0)
            tot_w += int(w or 0)
            tot_l += int(l or 0)
            tot_memo += int(memo or 0)
            tot_ff += int(ff or 0)
            tot_sub += int(sub or 0)
            tot_req += int(req or 0)
            print(
                f"[{done:2d}/{n}] idx={idx:2d} {ex.name[:44]:44s} rc={rc} {dt:5.1f}s "
                f"uniq={uniq} W={w} L={l} sub={sub} memo={memo} ff={ff} (usable={usable})",
                flush=True,
            )
            if rc != 0:
                print(f"   ERR: {err_tail}", flush=True)

    summary = {
        "done": done,
        "total": n,
        "pairwise_usable": usable,
        "winners": tot_w,
        "losers": tot_l,
        "unique_sublemmas_tested": tot_sub,
        "memo_hits": tot_memo,
        "fail_fast_skips": tot_ff,
        "llm_requests": tot_req,
    }
    print(f"\n[parallel] SUMMARY:\n{json.dumps(summary, indent=2)}", flush=True)


if __name__ == "__main__":
    main()
