# QUARRY: Planning to Hammer — Difficulty-Aware Decomposition for Automating Rocq Proofs

[![OOPSLA 2026](https://img.shields.io/badge/OOPSLA-2026-235A8C?style=flat-square)](https://doi.org/10.1145/3839497)
[![Project Website](https://img.shields.io/badge/Website-QUARRY-2E6F56?style=flat-square)](https://ningzhang-cs.github.io/QUARRY/)
[![Paper PDF](https://img.shields.io/badge/Paper-PDF-C05237?style=flat-square)](https://ningzhang-cs.github.io/QUARRY/assets/pdfs/QUARRY-paper.pdf)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-475569?style=flat-square)](LICENSE)

QUARRY is a planning-based automated theorem-proving system for
[Rocq/Coq](https://rocq-prover.org/) (OOPSLA 2026). Given a proof obligation,
it tries CoqHammer as a fast path, asks an LLM for candidate decompositions,
verifies each candidate in Rocq using temporarily `Admitted` sublemmas, ranks
valid candidates with a lightweight learned difficulty model, and recursively
discharges the selected sublemmas.

- **Project Page:** https://ningzhang-cs.github.io/QUARRY/
- **Paper (PDF):** https://ningzhang-cs.github.io/QUARRY/assets/pdfs/QUARRY-paper.pdf
- **DOI:** https://doi.org/10.1145/3839497

At a high level, an online run performs the following loop:

1. Load the target theorem and its preceding context.
2. Try CoqHammer when enabled.
3. Sample candidate decompositions (`[LEMMA]` blocks + `[TARGET]` proof) from
   the LLM and filter out ill-typed or circular candidates in Rocq.
4. Score sublemmas with the learned difficulty model, rank valid candidates by
   their hardest sublemma (`max`), and recursively solve the top-`B` candidate
   (`B = 1` by default).
5. Save kernel-checked proofs, summary statistics, and search traces.

## Repository Layout

```text
QUARRY/
├── src/strategy/recursive_decomposition/  # Core search, verification, and Algorithm 2 learner
├── src/evaluation/recursive_decompose/    # Evaluation runner and CLI
├── src/environment/                       # Rocq/SerAPI environment
├── src/coq_serapy_util/                   # Coq process and parsing helpers
├── src/dataset/                           # Dataset loaders
├── src/llm/                               # LLM providers and model settings
├── data/                                  # Benchmark datasets (3 dev + 3 test splits)
├── coq-projects/                          # TransBench Coq files and upstream project placeholders
├── experiments/                           # Recorded online results, proofs, and traces
│   ├── coqgym100_model200_max/
│   ├── wigderson100_model200_max/
│   └── transbench58_model200_max/
├── repro_tools/                           # Dataset prep, dense collection, training, and eval scripts
│   ├── data/coqgym_train_200.pkl          # 200 project-disjoint CoqGym training goals
│   ├── traces/coqgym_train_200_dense/     # Dense-supervision training traces
│   └── models/difficulty_model_200.json   # Learned Algorithm 2 difficulty model (28 features)
├── prompts/                               # Prompt templates
├── configs/                               # Configuration files
├── switches/                              # Exported opam switch definitions
├── verus2coq/                             # Rust/Verus-to-Rocq translation pipeline for TransBench
├── docs/                                  # Project website (GitHub Pages)
└── offline_replay.py                      # Standalone offline trace replay utility
```

## Benchmarks

The artifact evaluates on three test benchmarks (with matching dev splits under
`data/`):

| Benchmark | Dataset file (`data/`) | CLI name | Size | Declared Coq version |
| --- | --- | --- | ---: | --- |
| CoqGym100 | `COQGYM_TEST_SAMPLED_DATASET.pkl` | `test` | 100 | 8.11 |
| Wigderson100 | `COQ_WIGDERSON_TEST_SAMPLED_DATASET.pkl` | `wigderson_test` | 100 | 8.13 |
| TransBench58 | `TRANSBENCH_TEST_SAMPLED_DATASET.pkl` | `transbench_test` | 58 | 8.20 |

The corresponding development splits are `dev` (20), `wigderson_dev` (20), and
`transbench_dev` (15). TransBench Coq source files are bundled under
`coq-projects/transbench/`; Wigderson and CoqGym upstream source trees must be
placed locally before online runs (see
[Benchmark source trees](#benchmark-source-trees)).

## Recorded Main Results

Results recorded under `experiments/*_model200_max/` use the paper evaluation
budget (`model=openai/gpt-5.2`, `rollout=8`, `online_top_b=1`, `max_depth=5`,
`max_requests=60`, `max_minutes=10.0`, `hammer_timeout=30s`,
`ranking_aggregation=max`) with `repro_tools/models/difficulty_model_200.json`:

| Benchmark | Solved | Success Rate | Avg LLM Requests | Avg Tokens | Directory |
| --- | ---: | ---: | ---: | ---: | --- |
| CoqGym100 | 55 / 100 | 55.0% | 7.20 | 38.5K | `experiments/coqgym100_model200_max` |
| Wigderson100 | 52 / 100 | 52.0% | 9.75 | 45.6K | `experiments/wigderson100_model200_max` |
| TransBench58 | 9 / 58 | 15.5% | 15.28 | 46.9K | `experiments/transbench58_model200_max` |
| **Total** | **116 / 258** | **45.0%** | — | — | — |

Each directory contains `summary.json`, `records.json`, per-theorem `items/`,
kernel-checked `proofs/*.proof.txt` (zero `Admitted`), and `traces/`.

## Installation

Online proving requires Python 3.11+, opam, Coq/Rocq, SerAPI, and an LLM API
key. When CoqHammer is enabled, its external SMT/ATP backends must also be
available in `PATH`. Offline replay and difficulty-model retraining only need
Python 3.11+.

### 1. Install the Python environment

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 2. Install the Coq switches

QUARRY selects the opam switch `coq-<declared version>` for each theorem (or a
custom override via `QUARRY_COQ_SWITCH`). Only the switches needed by the chosen
benchmark have to be installed.

For the self-contained TransBench setup (`coq-8.20`):

```bash
opam init
opam repo add coq-released https://coq.inria.fr/opam/released
opam switch create coq-8.20 ocaml-base-compiler.4.14.2
opam install --switch=coq-8.20 \
  coq.8.20.1 coq-serapi.8.20.0+0.20.0 coq-hammer.1.3.2+8.20
eval "$(opam env --switch=coq-8.20 --set-switch)"
coqc --version
sertop --version
```

Exported switch definitions for legacy environments (`coq-8.11` for CoqGym100,
`coq-8.13` for Wigderson100) are provided under `switches/`:

```bash
opam switch import switches/coq-8.11 --switch=coq-8.11
opam switch import switches/coq-8.13 --switch=coq-8.13
```

CoqHammer's external SMT/ATP backends are platform-specific system packages;
ensure their executables are available in `PATH` before enabling Hammer.

### 3. Configure an LLM provider

```bash
cp .env.example .env
```

Set credentials for the provider you intend to use, e.g. for OpenRouter:

```dotenv
OPENROUTER_API_KEY=<your-key>
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
PROJECTS_ROOT=coq-projects
```

Optional controls include `OPENROUTER_REASONING`, `OPENROUTER_MAX_TOKENS`, and
`LLM_TIMEOUT_SEC`. The runner loads `.env` automatically.

### Benchmark source trees

TransBench works out of the box from `coq-projects/transbench/`. For Wigderson
and CoqGym, place the compiled upstream repositories at:

```text
coq-projects/coq-wigderson/
coq-projects/CoqGym/coq_projects/
```

On case-insensitive filesystems, note that CoqGym dataset paths expect the
capitalized directory name `CoqGym`. Alternatively, place the trees under any
root with the layout above and set `PROJECTS_ROOT` to its absolute path.

## Reproduction & Usage

### 1. Offline Replay (No LLM Calls or Coq Required)

Replay the recorded online `max` runs across all three benchmarks (`55/100`,
`52/100`, `9/58`):

```bash
python offline_replay.py --all --max-depth 5
```

Replay and compare ranking strategies on the bundled dense-supervision training
traces (`168` multi-outcome nodes):

```bash
python repro_tools/evaluate_difficulty_models.py \
  --trace-dir repro_tools/traces/coqgym_train_200_dense \
  --model-spec model200=repro_tools/models/difficulty_model_200.json

python offline_replay.py \
  --trace-dir repro_tools/traces/coqgym_train_200_dense --max-depth 5
```

The traces under `experiments/*_model200_max/traces/` are from the online
`B=1` runs and reproduce the recorded `max` results above. For multi-policy
ablations (Table 5), either evaluate on the bundled dense traces
(`repro_tools/traces/coqgym_train_200_dense/`) or collect dense test traces
with `--online-top-b 8 --online-try-all-topb --trace` (see step 3).

### 2. Difficulty Model Training (Paper Algorithm 2)

Retrain `repro_tools/models/difficulty_model_200.json` from the bundled
project-disjoint 200-goal dense traces:

```bash
python repro_tools/train_difficulty_paper.py \
  --trace-dir repro_tools/traces/coqgym_train_200_dense \
  --out-json repro_tools/models/difficulty_model_200.json \
  --aggregation max \
  --cv-folds 5 \
  --cv-group-by project_name
```

To rebuild the 200-goal training split and re-collect dense training traces
from scratch (requires compiled CoqGym training projects and LLM credentials):

```bash
python repro_tools/build_disjoint_coqgym_dataset.py \
  --out-pkl repro_tools/data/coqgym_train_200.pkl
python repro_tools/run_parallel_collect.py \
  --dataset-pkl repro_tools/data/coqgym_train_200.pkl \
  --trace-dir repro_tools/traces/coqgym_train_200_dense
```

### 3. Online Evaluation & Dense Test Trace Collection

Run online evaluation matching the paper configuration (`B=1`, `max`
aggregation):

```bash
python repro_tools/run_online_eval.py \
  --dataset-pkl data/COQGYM_TEST_SAMPLED_DATASET.pkl \
  --out-dir experiments/coqgym100_model200_max \
  --difficulty-model repro_tools/models/difficulty_model_200.json \
  --ranking-strategy weighted \
  --ranking-aggregation max \
  --model openai/gpt-5.2 \
  --rollout 8 \
  --online-top-b 1 \
  --max-depth 5 \
  --max-requests 60 \
  --max-minutes 10.0 \
  --hammer-timeout 30 \
  --workers 5 \
  --trace
```

Replace `--dataset-pkl` with `data/COQ_WIGDERSON_TEST_SAMPLED_DATASET.pkl` or
`data/TRANSBENCH_TEST_SAMPLED_DATASET.pkl` for the other benchmarks. To collect
dense-supervision traces on a test set for Table 5 offline replay, add
`--online-top-b 8 --online-try-all-topb` and then run `offline_replay.py` or
`python -m src.evaluation.recursive_decompose offline-replay`.

For the lower-level CLI and full option list, run:

```bash
python -m src.evaluation.recursive_decompose run --help
```

### 4. Unit Tests

```bash
python -m unittest discover -s src -p '*_test.py' -v
```

### Hammer & SerAPI Troubleshooting

- If Hammer reports a missing external backend, verify all four ATP/SMT
  executables are installed and reachable in `PATH`.
- If SerAPI emits an unexpected extra `Ack` around `hammer.`, set
  `COQ_SERAPI_TOLERATE_ACK=1`.
- Use `COQ_SERAPI_BACKEND_TIMEOUT` to raise SerAPI's backend timeout;
  `--hammer-timeout` separately controls CoqHammer's per-goal ATP limit.
- If a source file is not found, verify `PROJECTS_ROOT` and the case-sensitive
  paths under `coq-projects/`.

## License

The original QUARRY code is licensed under the [Apache License 2.0](LICENSE).
Bundled third-party benchmarks, datasets, and components remain subject to
their respective upstream terms. Please cite the paper if you use this code in
research.
