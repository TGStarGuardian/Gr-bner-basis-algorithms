# Evolver — specification

Status: draft v1
Glossary: [`CONTEXT.md`](../CONTEXT.md) (capitalized terms such as **Program**, **Stage** and **Niche** are defined there)
Decision records: [`docs/adr/`](adr/)

---

## 1. Purpose

Evolver is an offline command-line tool that improves a piece of source code by evolving it. An LLM proposes changes to the code, a user-supplied Evaluator checks and measures each changed version, and a database of every version tried so far decides what the LLM sees next. Over many iterations the code gets faster, or is replaced by a different, better algorithm for the same task.

The design follows DeepMind's AlphaEvolve (2025): an asynchronous loop of *sample → prompt → propose → apply → evaluate → store*, with a population organized as several Islands, each holding a MAP-Elites grid.

### 1.1 Goals

- Optimize code for speed, throughput or any other measurable property, and discover new algorithms for a fixed task.
- Work for any programming language and any execution target: CPU, multi-core, GPU, TPU, FPGA, distributed systems. Evolver never compiles or runs the evolved code itself; the user's Evaluator does.
- Run on a single machine, operated by a single user, from the command line.
- Make every Run reproducible as far as an LLM allows, inspectable afterwards, and resumable after a crash or stop.
- Spend money deliberately: LLM cost is tracked, capped and reported.

### 1.2 Non-goals for v1

- No multi-user service, web UI or shared database.
- No Evolver-managed remote workers. Remote hardware is reached by Stage commands (ADR 0005).
- No evolution across multiple source files; one file, possibly with several Evolve blocks.
- No evolution of prompts (meta-prompt evolution), no adaptive model mix, no embedding-based diversity. The data model records what these features will need (see §16).

---

## 2. How a user works with Evolver

```
evolver init my-problem/        # create a Problem skeleton
# edit problem.toml, the seed source and the Stage scripts
evolver check my-problem/       # run the Seed through every Stage; no LLM calls
evolver run my-problem/         # start a Run; live dashboard in the terminal
evolver status runs/<run-id>/   # from another terminal
evolver resume runs/<run-id>/   # after a stop or crash
evolver best runs/<run-id>/     # print or export the best Program
evolver report runs/<run-id>/   # write report.html
```

A **Problem** is a directory the user owns. A **Run** is one execution of the loop on one Problem; it writes to its own run directory.

---

## 3. Defining a Problem

### 3.1 Problem directory

```
my-problem/
├── problem.toml          # all configuration (§3.3)
├── src/matmul.c          # the Seed: source file containing Evolve blocks
├── stages/               # Stage scripts referenced from problem.toml
│   ├── build.sh
│   ├── correctness.sh
│   └── benchmark.sh
├── background/           # optional: reference material shown to the LLM
│   └── cpu-optimization-notes.md
├── fitness.py            # optional: custom Fitness function (§6.4)
└── prompt.j2             # optional: custom prompt template (§8)
```

Any other files (headers, test data, build files) may live in the directory; they are copied into each evaluation's working directory (§9.2).

### 3.2 Evolve blocks

The source file marks the regions the LLM may change:

```c
#include "matmul.h"

// EVOLVE-BLOCK-START kernel
void matmul(const float *a, const float *b, float *c, int n) {
    for (int i = 0; i < n; i++)
        for (int j = 0; j < n; j++) {
            float s = 0;
            for (int k = 0; k < n; k++) s += a[i*n+k] * b[k*n+j];
            c[i*n+j] = s;
        }
}
// EVOLVE-BLOCK-END
```

Rules:

- A marker is any line containing `EVOLVE-BLOCK-START` or `EVOLVE-BLOCK-END`, so any comment syntax works (`//`, `#`, `--`, `;`).
- `EVOLVE-BLOCK-START` may be followed by a name (`[A-Za-z0-9_-]+`). Unnamed blocks are named `block1`, `block2`, … in file order. Names must be unique.
- Blocks may not nest or overlap. A file must contain at least one block.
- Text outside blocks is never changed. Marker lines themselves are never changed.
- The Seed must be complete and pass every Stage; it may be trivially simple.

### 3.3 `problem.toml`

A complete example for the reference Problem (§15):

```toml
[problem]
name = "matmul-cpu"
description = """
Multiply two n×n float32 matrices (row-major). Results must match the
reference within 1e-4 relative error. Optimize for speed on this machine
(x86-64, AVX2, 8 cores) for n in {256, 1024}.
"""
source = "src/matmul.c"
background = ["background/cpu-optimization-notes.md"]   # optional
seed = 1234                                               # random seed for Evolver's own choices

[fitness]
score = "latency_ms"          # a Score name...
direction = "minimize"        # ...and a direction
# function = "fitness.py:fitness"   # alternative: custom function (§6.4)
margin = 0.02                 # a Child must beat an Elite by ≥ 2 % (§6.5)
z = 2.0                       # ...and by ≥ 2 standard errors when Scores carry uncertainty

[[features]]                  # 1 to 3 Features, required (§6.2)
name = "complexity"
source = "builtin:complexity"
[[features]]
name = "small_n_latency"
source = "score:latency_small_ms"

[resources]                   # named capacities (§9.3)
bench_cpu = 1

[[stages]]
name = "build"
command = "bash stages/build.sh"
timeout_s = 120

[[stages]]
name = "correctness"
command = "bash stages/correctness.sh"
timeout_s = 60

[[stages]]
name = "benchmark"
command = "bash stages/benchmark.sh"
timeout_s = 300
resources = { bench_cpu = 1 }
pass_if = ["latency_ms < 5000"]
reevaluate = true             # eligible for re-evaluation (§9.6)

[islands]
count = 4
migration_interval = 50       # evaluations per Island between Migrations
migrants = 2
reset_interval = 0            # 0 = Island resets disabled (§6.7)

[sampling]
exploit = 0.7
explore = 0.2
global_top = 0.1
global_top_k = 5
temperature = 1.0
inspirations_top = 2
inspirations_distant = 2
include_failed_sibling = true

[proposals]
full_rewrite_rate = 0.1
full_rewrite_below_lines = 30

[[models]]
id = "claude-haiku-5-5"
weight = 0.8
input_usd_per_mtok = 1.0      # example values: set your provider's current prices
output_usd_per_mtok = 5.0
[[models]]
id = "claude-opus-5-5"
weight = 0.2
input_usd_per_mtok = 5.0
output_usd_per_mtok = 25.0

[llm]
max_concurrent_calls = 4
max_output_tokens = 8000
temperature = 1.0

[budget]                      # the Run stops at whichever limit is hit first
max_evaluations = 500
max_cost_usd = 20.0
max_wall_clock_h = 0          # 0 = unlimited
target_fitness = 0            # 0 = unset
plateau_evaluations = 0       # stop after N evaluations without a new best; 0 = unset

[reevaluation]
enabled = true
top_k = 3
runs = 1

[isolation]
backend = "subprocess"        # or "docker"
# image = "evolver-matmul:latest"
```

Defaults for every key are listed in §14. Unknown keys are an error.

### 3.4 Stage contract

Each Stage is an external command. For each Program and Stage, Evolver:

1. Prepares the Program's working directory (§9.2) and runs `command` through the shell with that directory as the current directory.
2. Sets these environment variables:

| Variable | Meaning |
|---|---|
| `EVOLVER_PROGRAM` | Absolute path of the Program's source file inside the working directory |
| `EVOLVER_RESULT` | Absolute path where the Stage must write its result JSON |
| `EVOLVER_STAGE` | Stage name |
| `EVOLVER_PROGRAM_ID` | Program id |
| `EVOLVER_ATTEMPT` | `1` for the first evaluation, `2`, `3`, … for re-evaluations |
| `EVOLVER_WORKDIR` | Absolute path of the working directory |
| `EVOLVER_SEED_SCORES` | Path of a JSON file with the Seed's Scores (absent while evaluating the Seed) |

3. Waits for exit, or kills the process group at `timeout_s`.

The result file:

```json
{
  "passed": true,
  "scores": {
    "latency_ms":       {"value": 12.1, "stderr": 0.21, "n": 5},
    "latency_small_ms": 0.42,
    "peak_mem_mb":      {"value": 34.0}
  },
  "feedback": "n=1024: 12.1 ms (σ 0.5). L1 miss rate 3.1 %."
}
```

- `passed` (required, boolean).
- `scores` (optional): each value is a number, or an object with `value` and optionally `stderr` (standard error of the value), `n` (number of samples) or `samples` (array of raw samples; Evolver derives `value` = median and `stderr` from them when given).
- `feedback` (optional): free text shown to the LLM. Evolver keeps the last 2,000 characters.

Outcome rules:

- Exit code ≠ 0, missing or invalid result file → the Stage fails. Evolver records the last 2,000 characters of stderr as Feedback.
- Timeout → the Stage fails with Feedback `"timed out after <n> s"`.
- `passed: false` → the Stage fails with the reported Scores and Feedback.
- `passed: true` but a `pass_if` condition is false → the Stage fails; Feedback names the condition.
- `pass_if` entries have the form `<score> <op> <number>` with `op` one of `< <= > >= == !=`.

Score names must be unique across Stages. A Program's Scores are the union of the Scores of all Stages it ran.

### 3.5 LLM-judged Stages

A Stage may have `kind = "llm_judge"` instead of a command:

```toml
[[stages]]
name = "readability"
kind = "llm_judge"
rubric = "rubric.md"          # what to judge and how
score = "readability"         # Score name to write, value in [0, 1]
model = "claude-haiku-5-5"
pass_if = ["readability >= 0.3"]
```

Evolver sends the rubric and the Program's Evolve blocks to the model, which must answer with a score in [0, 1] and a short justification. The score becomes a Score, the justification becomes Feedback, and the call's cost counts towards the budget. Judge Stages behave exactly like command Stages in every other respect.

---

## 4. Architecture

### 4.1 Components

```mermaid
flowchart LR
  subgraph CLI
    cmd[CLI commands]
    dash[Dashboard]
  end
  subgraph Core
    ctrl[Controller]
    db[(Program database)]
    samp[Sampler]
    pb[Prompt builder]
    router[Model router]
    llm[LLMClient]
    apply[Proposal applier]
    sched[Evaluation scheduler]
    runner[Stage runners]
    budget[Budget tracker]
  end
  subgraph Run directory
    sqlite[(run.sqlite)]
    files[programs/, best/, events.jsonl]
  end
  cmd --> ctrl
  ctrl --> samp --> db
  ctrl --> pb --> router --> llm
  ctrl --> apply
  ctrl --> sched --> runner
  runner --> sched
  sched --> db
  ctrl --> budget
  db --> sqlite
  ctrl --> files
  dash -. reads .-> sqlite
```

| Component | Responsibility |
|---|---|
| **Controller** | Owns the Run. Starts proposal workers, enforces backpressure and the budget, handles Migration timing, shutdown and resume. |
| **Program database** | Single-writer actor holding the Archive, Islands and Niche grids. All reads and writes go through its command queue. |
| **Sampler** | Chooses a Parent and Inspirations for an Island (§7). Pure function of database state and a random generator. |
| **Prompt builder** | Renders the prompt from the Jinja template, the Problem, the Background, the Parent and the Inspirations (§8). |
| **Model router** | Picks a model for each Proposal according to the configured weights. |
| **LLMClient** | Sends one request to one model and returns text, token counts and cost (ADR 0001). |
| **Proposal applier** | Parses the LLM response and applies it to the Parent's source, producing a Child or a recorded failure (§10). |
| **Evaluation scheduler** | Queues Children through the Stages in order, respecting Resource capacities (§9.3). |
| **Stage runners** | Execute one Stage on one Program: subprocess, Docker or LLM judge (§9.4). |
| **Budget tracker** | Accumulates evaluations, cost and time; tells the Controller when a limit is reached. |
| **Dashboard** | Live terminal view; reads the database, never writes. |

All components except Stage runners live in one Python process using `asyncio`. Stage commands run as child processes or containers.

### 4.2 The loop

Each proposal worker repeats:

```mermaid
sequenceDiagram
  autonumber
  participant W as Proposal worker
  participant DB as Program database
  participant S as Sampler
  participant P as Prompt builder
  participant R as Model router / LLMClient
  participant A as Proposal applier
  participant E as Evaluation scheduler
  participant X as Stage runner

  W->>W: wait until pending Children < limit
  W->>DB: next Island (round-robin)
  W->>S: sample(Island)
  S->>DB: read Elites, Niches, failures
  S-->>W: Parent, Inspirations
  W->>P: render(Parent, Inspirations)
  P-->>W: prompt, template version
  W->>R: complete(prompt)
  R-->>W: response, tokens, cost
  W->>A: apply(Parent, response)
  alt applied and not a duplicate
    A-->>W: Child source
    W->>DB: insert Child (queued)
    W->>E: submit(Child)
    loop each Stage in order
      E->>E: acquire Stage Resources
      E->>X: run(Child, Stage)
      X-->>E: StageResult
      E->>DB: record StageResult
      E->>E: release Resources
    end
    E->>DB: finish(Child) → place in Niche, maybe Elite
  else parse/apply failed or duplicate
    A-->>W: failure reason
    W->>DB: insert Child (invalid / duplicate)
  end
```

Concurrency rules:

- **Proposal workers**: `llm.max_concurrent_calls` workers run in parallel.
- **Backpressure**: a worker may only start a new Proposal while the number of Children that are `queued` or `evaluating` is below `max_pending_children`. The default is twice the capacity of the most constrained Resource used by the first Stage, or twice the `local` capacity if the first Stage declares none. This keeps Proposals based on recent database state and avoids paying for Proposals that would wait a long time.
- **Islands** are served round-robin, so all Islands advance at a similar rate.
- **Stages** of different Children run concurrently, limited only by Resources. Stages of one Child run strictly in order.

### 4.3 Evaluation cascade

```mermaid
flowchart TD
  q[Child queued] --> s1{Stage 1}
  s1 -- fail --> f[Failed at Stage 1<br/>Scores + Feedback kept]
  s1 -- pass --> s2{Stage 2}
  s2 -- fail --> f2[Failed at Stage 2]
  s2 -- pass --> sn{Stage N}
  sn -- fail --> fn[Failed at Stage N]
  sn -- pass --> ev[Evaluated:<br/>Fitness computed]
  ev --> place[Placed in Niche on its Island]
  place --> top{Entered Island top-k?}
  top -- yes, re-evaluation on --> re[Re-run reevaluate Stages,<br/>merge Scores, re-place]
  top -- no --> done[Done]
  re --> done
```

Cheap Stages come first, so expensive Stages only run for Programs that are likely to be good.

---

## 5. Program lifecycle

```mermaid
stateDiagram-v2
  [*] --> proposed: LLM response received
  proposed --> invalid: Proposal could not be parsed or applied
  proposed --> duplicate: same Evolve blocks as an existing Program
  proposed --> queued: Child source built
  queued --> evaluating: first Stage starts
  evaluating --> evaluating: Stage passed, next Stage starts
  evaluating --> failed: a Stage failed or timed out
  evaluating --> evaluated: last Stage passed
  queued --> cancelled: Run stopped before evaluation
  evaluating --> queued: Run resumed after interruption
  evaluated --> evaluated: re-evaluation merged
  invalid --> [*]
  duplicate --> [*]
  failed --> [*]
  cancelled --> [*]
```

- Only `evaluated` Programs have a Fitness and can occupy a Niche.
- Being an Elite is not a state: it is a relation between a Program and a Niche on an Island, and it changes as better Programs arrive.
- `failed`, `invalid` and `duplicate` Programs stay in the Archive. Their Feedback feeds later prompts (§7.2) and the report.
- **Duplicates** are detected by hashing the Evolve blocks after normalizing whitespace (collapsing runs of spaces and tabs, removing trailing whitespace and blank lines). Duplicates are never evaluated.
- On resume, Programs left in `evaluating` return to `queued` and restart at the first Stage they had not passed. Completed Stage results are never re-run.

---

## 6. Program database

### 6.1 Contents

The database holds the Archive (every Program and every Stage result) and, for each Island, its members and its grid of Niches. It is persisted in SQLite (§11); the in-memory grids are an index that can always be rebuilt from SQLite.

### 6.2 Features and Niches

The Problem declares 1 to 3 Features. Each Feature has a source:

| Source | Value |
|---|---|
| `builtin:complexity` | Size of the Evolve blocks: AST node count for Python sources, otherwise the number of lexical tokens (identifiers, numbers, operators, brackets). |
| `builtin:length` | Number of non-blank characters in the Evolve blocks. |
| `score:<name>` | The value of a Score reported by a Stage. |

A Program that is `evaluated` but lacks a Feature's Score is a configuration error, reported once and the Program is kept out of the grids.

Each Feature's range is split into `intervals` (default 10) intervals. A Niche is one combination of intervals, so a grid has at most 10, 100 or 1,000 Niches.

Intervals are **adaptive**:

- While fewer than 20 Programs have been evaluated, intervals divide the observed range `[min, max]` evenly.
- From then on, interval boundaries are the quantiles of the Feature's values across all evaluated Programs, recomputed every 50 newly evaluated Programs.
- After a recompute, every Island's grid is rebuilt from that Island's members (§6.3), so no information is lost.

A Problem may instead give fixed boundaries: `boundaries = [10, 50, 100, 500]`.

### 6.3 Islands and members

- There are `islands.count` Islands. At the start of a Run the Seed is a member of every Island.
- A Child becomes a member of its Parent's Island.
- Migration adds an existing Program as a member of another Island; it does not copy the Program.
- An Island's grid is a view over its members: each Niche holds the best member whose Feature values fall into it, judged by the rule in §6.5.

### 6.4 Fitness

Fitness is a single number; higher is always better internally.

- **Score-based** (default): `fitness.score` and `fitness.direction`. For `maximize`, Fitness = value. For `minimize`, Fitness = −value. The Score's uncertainty, if given, carries over.
- **Function-based**: `fitness.function = "fitness.py:fitness"` names a Python function `fitness(scores: dict[str, float]) -> float`, higher is better. It has no uncertainty.

Evolver also stores the **speedup over the Seed** for the Fitness Score: `seed / value` for `minimize`, `value / seed` for `maximize`. Reports and prompts show both the raw Score and the speedup ("4.3× faster than the Seed, 12.1 ms"). For function-based Fitness, the speedup is computed on Fitness itself when both values are positive, otherwise omitted.

### 6.5 Comparing two Programs

Program A is **better than** Program B when:

```
Δ = Fitness(A) − Fitness(B)
Δ > margin × |Fitness(B)|            and
Δ > z × sqrt(se(A)² + se(B)²)        (only when standard errors are known)
```

`margin` and `z` come from `[fitness]`. When neither Program has a standard error, the second condition is skipped. If neither Program is better than the other, the one with the smaller `builtin:length` is kept, so simpler code wins ties.

### 6.6 Inserting an evaluated Program

1. Compute Fitness, speedup and Feature values.
2. Find the Niche on the Program's Island.
3. If the Niche is empty, or the Program is better than the current Elite (§6.5), the Program becomes the Elite.
4. Update the Run's best Program and `best/` if the Program is better than the current best.
5. If re-evaluation is enabled and the Program is now among its Island's `top_k` Elites by Fitness, schedule a re-evaluation (§9.6).
6. Increment the Island's evaluation counter and run Migration if due (§6.7).

### 6.7 Migration and resets

- **Ring Migration**: Islands are ordered 0…n−1. Each time Island *i* completes `migration_interval` evaluations, its `migrants` best Elites by Fitness become members of Island *(i+1) mod n*. They enter the receiving grid under the normal rule (§6.6 step 3). Each Migration is recorded.
- **Island resets** (disabled when `reset_interval = 0`): every `reset_interval` evaluations across the Run, Islands are ranked by their best Fitness. The worse half (rounded down) lose all members, then each receives the best Elite of a randomly chosen surviving Island as its only member.
- Evolver warns at start-up when `max_evaluations / islands.count < 100`, and suggests fewer Islands.

---

## 7. Sampling

### 7.1 Parent

For the Island being served, draw one of three policies with probabilities `exploit`, `explore` and `global_top` (normalized to sum to 1):

- **exploit**: choose among the Island's Elites with probability proportional to `exp(r / temperature)`, where `r` = 1 for the best Elite down to 0 for the worst (rank-based, so the scale of Fitness does not matter).
- **explore**: choose an occupied Niche uniformly at random; its Elite is the Parent.
- **global_top**: choose uniformly among the Run's `global_top_k` best Programs, from any Island. The resulting Child still joins the served Island.

### 7.2 Inspirations

In order, without repeats and excluding the Parent:

1. The Island's `inspirations_top` best Elites.
2. `inspirations_distant` Elites from the Niches farthest from the Parent's Niche (Euclidean distance between interval indices; ties broken at random).
3. If `include_failed_sibling` is on: the most recent `failed` or `invalid` Child of this Parent, shown with its failing Stage and Feedback so the LLM avoids the same mistake.

Fewer Inspirations are used when not enough exist.

---

## 8. Prompt construction

The prompt is rendered from a Jinja template. Evolver ships a default template; a Problem may supply its own `prompt.j2`. The template receives:

| Variable | Content |
|---|---|
| `problem` | name, description |
| `background` | text of the Background files, truncated to `prompt.background_max_tokens` (default 20,000) |
| `parent` | full source with Evolve blocks marked; Fitness, speedup, all Scores, and Feedback per Stage |
| `inspirations` | for each: its Evolve blocks only, Fitness, speedup, key Scores; for a failed sibling, the failing Stage and its Feedback |
| `output_format` | `"edits"` or `"rewrite"` with the exact syntax to use (§10) |
| `instruction` | one variant from `prompt.instruction_variants` |

The default template has these sections, in order: system instructions (role, rules, output format), Problem description and Background, the Parent, the Inspirations, the task ("propose one change that improves Fitness; explain the idea in one paragraph before the edits").

**Variation**: for each prompt Evolver picks one instruction variant at random and shuffles the order of Inspirations. Nothing else varies.

**Caching**: the system instructions, Problem description and Background form a fixed prefix; the LLMClient marks it for prompt caching where the provider supports it.

**Versioning**: every Program records `template_version` (hash of the template text plus the chosen variant index), so prompt variants can be compared, and evolved later (§16).

---

## 9. Evaluation

### 9.1 The Seed

At the start of a Run (and in `evolver check`) the Seed runs through every Stage. If it fails any Stage the Run aborts with that Stage's Feedback. The Seed's Scores are written to `seed_scores.json` and used for speedups and `EVOLVER_SEED_SCORES`.

### 9.2 Working directories

For each Program, Evolver copies the Problem directory (excluding `background/` and any run directories) into `programs/<id>/work/`, and writes the Program's source over the source file. All Stages of that Program use the same working directory, so build outputs persist between Stages. After the Program finishes, the working directory is deleted unless `isolation.keep_workdirs = true`. Stage outputs are kept (§11.2).

### 9.3 Resources

- `[resources]` declares named capacities. An implicit Resource `local` has capacity = number of CPU cores.
- A Stage declares the Resources it needs: `resources = { bench_cpu = 1 }`. A Stage that declares none uses `local = 1`.
- The scheduler starts a Stage only when all its Resources are available, and holds them until the Stage ends. Waiting Stages are served first-in, first-out per Resource set.
- LLM calls never use Resources.

Typical uses: `bench_cpu = 1` for exclusive timing, `gpu0 = 1`, `fpga_board = 1`, `cluster_jobs = 8`.

### 9.4 Stage runners

| Runner | Used when | Behavior |
|---|---|---|
| Subprocess | `isolation.backend = "subprocess"` (default) | Runs the command in a new process group, in the working directory; optional `memory_limit_mb` per Stage via OS resource limits; kills the group on timeout. |
| Docker | `isolation.backend = "docker"` | Runs the command in a fresh container of `isolation.image` with the working directory mounted; network disabled unless `isolation.network = true`. |
| LLM judge | Stage `kind = "llm_judge"` | §3.5. |

The subprocess backend does not sandbox the code: LLM-written code runs with the user's permissions (ADR 0002).

### 9.5 Scores with uncertainty

When a Score has `samples`, Evolver sets `value` = median and `stderr` = 1.2533 × σ / √n (standard error of the median for roughly normal data). When it has `value` and `stderr`, they are used directly. Otherwise the Score is treated as exact.

### 9.6 Re-evaluation

When enabled, a Program entering its Island's `top_k` (§6.6) is re-run `runs` more times through the Stages marked `reevaluate = true`, with `EVOLVER_ATTEMPT` incremented. Results are merged per Score:

- both attempts have `stderr`: inverse-variance weighted mean and combined standard error;
- otherwise: mean of the values, and `stderr` = standard deviation of the attempts' values / √(number of attempts).

The Program is then re-placed (§6.6); it may lose its Niche if the merged Fitness is lower. If any re-evaluation attempt fails a Stage, the Program is marked `failed` and leaves all grids.

---

## 10. Proposal format

The prompt asks for one of two formats.

**Edits** (default). One or more blocks:

```
<<<<<<< SEARCH
            for (int k = 0; k < n; k++) s += a[i*n+k] * b[k*n+j];
=======
            for (int k = 0; k < n; k += 4) {
                s += a[i*n+k]   * b[k*n+j]     + a[i*n+k+1] * b[(k+1)*n+j]
                   + a[i*n+k+2] * b[(k+2)*n+j] + a[i*n+k+3] * b[(k+3)*n+j];
            }
>>>>>>> REPLACE
```

**Rewrite**. Replaces the whole body of one named Evolve block:

```
<<<<<<< BLOCK kernel
...new contents...
>>>>>>> BLOCK
```

Choosing the format: rewrite is requested when the Parent's Evolve blocks total fewer than `full_rewrite_below_lines` lines, or with probability `full_rewrite_rate`; otherwise edits.

Applying edits, in order of appearance:

- The SEARCH text must occur exactly once in the current source, entirely inside one Evolve block, not touching marker lines.
- Each edit applies to the result of the previous one.
- Text outside the edit blocks in the response (the explanation) is stored as the Proposal's rationale.

Any violation — no blocks found, SEARCH text not found or found twice, an edit crossing a block boundary, an unknown block name — makes the Child `invalid`. The reason is stored as its Feedback, the LLM is not asked again, and the Child can appear as a failed sibling Inspiration (§7.2).

---

## 11. Persistence

### 11.1 SQLite data model (`run.sqlite`)

```mermaid
erDiagram
  RUN ||--o{ PROGRAM : contains
  PROGRAM ||--o{ STAGE_RESULT : has
  STAGE_RESULT ||--o{ SCORE : reports
  PROGRAM ||--o{ ISLAND_MEMBER : "is member via"
  PROGRAM ||--o| LLM_CALL : "produced by"
  PROGRAM }o--o| PROGRAM : "parent of"
  PROGRAM ||--o{ INSPIRATION_LINK : "inspired by"
  PROGRAM ||--o{ MIGRATION : "migrated in"

  RUN {
    text id PK
    text problem_name
    text config_toml
    int random_seed
    text evolver_version
    text status
    text started_at
  }
  PROGRAM {
    text id PK
    text parent_id FK
    int island_id
    text status
    text source
    text blocks_hash
    text proposal_text
    text proposal_format
    text rationale
    text failure_reason
    real fitness
    real fitness_stderr
    real speedup
    text features_json
    text model_id
    text template_version
    int iteration
    text created_at
  }
  STAGE_RESULT {
    int id PK
    text program_id FK
    text stage
    int attempt
    int passed
    text feedback
    real duration_s
    int exit_code
    text started_at
  }
  SCORE {
    int stage_result_id FK
    text name
    real value
    real stderr
    int n
  }
  ISLAND_MEMBER {
    int island_id
    text program_id FK
    text joined_via
    text joined_at
  }
  LLM_CALL {
    int id PK
    text program_id FK
    text model_id
    int input_tokens
    int output_tokens
    int cached_tokens
    real cost_usd
    real latency_s
    text error
  }
  INSPIRATION_LINK {
    text child_id FK
    text inspiration_id FK
    int position
  }
  MIGRATION {
    int id PK
    text program_id FK
    int from_island
    int to_island
    text at
  }
```

- `ISLAND_MEMBER.joined_via` is `seed`, `child`, `migration` or `reset`.
- Niche grids and interval boundaries are not stored; they are rebuilt from Feature values on load.
- Writes happen in the database actor only; SQLite runs in WAL mode so `status`, the dashboard and the report can read concurrently.

### 11.2 Run directory

```
runs/<run-id>/                  # run-id = <problem-name>-<UTC timestamp>
├── run.sqlite                  # the Archive; source of truth
├── config.lock.toml            # fully resolved config: defaults filled in, random seed, Evolver version, template hash
├── seed_scores.json
├── programs/<program-id>/
│   ├── source.<ext>            # the Program's full source
│   ├── proposal.txt            # raw LLM response
│   ├── prompt.txt              # rendered prompt
│   └── stages/<stage>.<attempt>.{json,stdout,stderr}   # last 64 KB of each stream
├── best/source.<ext>           # always the current best Program
├── events.jsonl                # append-only event log
└── report.html                 # written by `evolver report` and at the end of a Run
```

`events.jsonl` records one JSON object per line with `ts`, `type` and type-specific fields. Types: `run_started`, `run_resumed`, `run_stopped`, `proposal_requested`, `proposal_received`, `child_invalid`, `child_duplicate`, `stage_started`, `stage_finished`, `program_evaluated`, `new_elite`, `new_best`, `migration`, `island_reset`, `reevaluated`, `intervals_recomputed`, `llm_error`, `run_paused`, `budget_reached`.

### 11.3 Stopping and resuming

- The Run stops when any budget limit is reached, or on the first Ctrl-C: no new Proposals start, in-flight LLM calls and Stages are allowed to finish, then the Run exits with status `stopped`. A second Ctrl-C kills running Stages; their Programs return to `queued` on resume.
- `evolver resume <run-dir>` reads `config.lock.toml` (the Problem directory must still exist and its Stage scripts must be unchanged; Evolver checks their hashes and refuses to resume otherwise, unless `--force`), rebuilds the grids from SQLite, requeues interrupted Programs, and continues with the remaining budget. Budget limits may be raised with flags, e.g. `--max-cost-usd 40`.

---

## 12. LLM layer

```python
class LLMClient(Protocol):
    async def complete(self, request: LLMRequest) -> LLMResponse: ...

@dataclass
class LLMRequest:
    model_id: str
    system: str              # cacheable prefix
    user: str
    max_output_tokens: int
    temperature: float

@dataclass
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    cost_usd: float
    latency_s: float
```

- `AnthropicClient` implements the protocol with the Anthropic Python SDK, using prompt caching for `system`. The API key is read from `ANTHROPIC_API_KEY`.
- `FakeLLMClient` returns scripted responses for tests (§13).
- Other providers are added as further implementations; nothing else changes (ADR 0001).
- **Model router**: picks a model for each Proposal at random according to `[[models]].weight`. Every Program records its model.
- **Cost**: computed from token counts and the prices in `[[models]]`. Cached input tokens are priced at the provider's cache-read rate if `cache_read_usd_per_mtok` is set, else at the input rate.
- **Errors**: rate-limit and server errors are retried with exponential backoff (1 s doubling to 60 s, up to 5 attempts). After 10 consecutive failed requests the Run **pauses**: no new Proposals, Stages continue, and Evolver retries one request per minute; it resumes automatically on success. Authentication errors stop the Run immediately.

---

## 13. Testing

- **Unit tests** for each component: Evolve block parsing, Proposal parsing and application, Feature computation, adaptive intervals, the comparison rule (§6.5), Niche insertion, sampling distributions (statistical tests with a fixed seed), Migration, resets, score merging, Resource scheduling, budget accounting, config validation.
- **End-to-end tests with `FakeLLMClient`**: scripted Proposals run against toy Problems whose Stages are small Python scripts with known Scores (for example, "Fitness = number of `x` characters in the block"). These cover a full Run, invalid and duplicate Proposals, Stage failures and timeouts, Migration, re-evaluation, pause on LLM errors, stop and resume (including killing the process mid-Stage), and report generation. They are deterministic and cost nothing.
- **Manual smoke test** against the real API: the reference Problem with `max_evaluations = 20` and `max_cost_usd = 1`.

---

## 14. Configuration reference

| Key | Default | Notes |
|---|---|---|
| `problem.name` | required | |
| `problem.description` | required | shown to the LLM |
| `problem.source` | required | path of the Seed source |
| `problem.background` | `[]` | text or Markdown files |
| `problem.seed` | random, recorded in lock file | Evolver's random generator |
| `fitness.score` / `fitness.direction` | required unless `fitness.function` | |
| `fitness.function` | unset | `file.py:function` |
| `fitness.margin` | `0.0` | relative; set ≈0.02 for timing |
| `fitness.z` | `2.0` | used only with standard errors |
| `features` | required, 1–3 entries | `name`, `source`, optional `intervals` (10) or `boundaries` |
| `resources.<name>` | — | integer capacity; `local` implicit |
| `stages` | required, ≥1 | `name`, `command` or `kind="llm_judge"`, `timeout_s` (600), `resources`, `pass_if`, `reevaluate` (false), `memory_limit_mb` |
| `islands.count` | `4` | |
| `islands.migration_interval` | `50` | |
| `islands.migrants` | `2` | |
| `islands.reset_interval` | `0` (off) | |
| `sampling.exploit` / `explore` / `global_top` | `0.7` / `0.2` / `0.1` | |
| `sampling.global_top_k` | `5` | |
| `sampling.temperature` | `1.0` | |
| `sampling.inspirations_top` / `inspirations_distant` | `2` / `2` | |
| `sampling.include_failed_sibling` | `true` | |
| `proposals.full_rewrite_rate` | `0.1` | |
| `proposals.full_rewrite_below_lines` | `30` | |
| `models` | required, ≥1 | `id`, `weight`, prices per million tokens |
| `llm.max_concurrent_calls` | `4` | |
| `llm.max_output_tokens` | `8000` | |
| `llm.temperature` | `1.0` | |
| `llm.max_pending_children` | derived (§4.2) | |
| `prompt.template` | built-in | path to `.j2` |
| `prompt.instruction_variants` | built-in list | |
| `prompt.background_max_tokens` | `20000` | |
| `budget.max_evaluations` | `500` | Children that started evaluation |
| `budget.max_cost_usd` | `20.0` | LLM cost, including judge Stages |
| `budget.max_wall_clock_h` | `0` (off) | |
| `budget.target_fitness` | unset | |
| `budget.plateau_evaluations` | `0` (off) | |
| `reevaluation.enabled` | `false` | |
| `reevaluation.top_k` / `runs` | `3` / `1` | |
| `isolation.backend` | `"subprocess"` | or `"docker"` |
| `isolation.image` | — | required for Docker |
| `isolation.network` | `false` | Docker only |
| `isolation.keep_workdirs` | `false` | |

`evolver check` validates the whole file, including that every Feature `score:` source and the Fitness Score are reported by some Stage when the Seed runs.

---

## 15. Reference Problems

v1 ships with example Problems used for development and documentation:

1. **`matmul-cpu`** (primary): the C matrix multiply in §3. Stages: `build` (compile with `-O3 -march=native`), `correctness` (compare against a reference on random inputs, several sizes), `benchmark` (5 timed runs after 2 warm-ups for each n, reporting `latency_ms` with samples and `latency_small_ms`). Needs only a C compiler.
2. **`matmul-cuda`** (when an NVIDIA GPU is available): the same task as a CUDA kernel, using a `gpu0 = 1` Resource for the benchmark Stage. Exercises Resource scheduling.
3. **`toy-*`**: tiny Problems with Python Stage scripts for the end-to-end tests (§13).

---

## 16. Designed-for extensions

The v1 data model already records what these need:

| Extension | Relies on |
|---|---|
| Meta-prompt evolution: prompt templates evolve in their own population, scored by the improvements their Children achieve | `PROGRAM.template_version`, Parent/Child Fitness |
| Adaptive model mix: shift `weight` towards models with the best improvement per dollar | `PROGRAM.model_id`, `LLM_CALL.cost_usd`, Fitness deltas |
| Embedding-based diversity as a Feature | a new `builtin:embedding_cluster` Feature source |
| Multi-file evolution | Evolve block names become `file:block`; Proposal edits carry a path |
| Remote evaluation workers | a new Stage runner; the scheduler and Resources are unchanged |

---

## 17. Class overview

```mermaid
classDiagram
  direction LR
  class Controller {
    +run()
    +resume()
    -proposal_worker()
    -maybe_migrate(island)
  }
  class RunConfig
  class ProblemSpec {
    +source_path
    +blocks: list~EvolveBlock~
    +stages: list~StageSpec~
    +features: list~FeatureSpec~
  }
  class Program {
    +id
    +parent_id
    +island_id
    +status
    +source
    +fitness
    +speedup
    +features
  }
  class StageResult {
    +stage
    +attempt
    +passed
    +scores: dict~str, Score~
    +feedback
  }
  class Score {
    +value
    +stderr
    +n
  }
  class ProgramDatabase {
    +insert(program)
    +finish(program, results)
    +sample_context(island)
    +migrate(src, dst, k)
    +best()
  }
  class Island {
    +id
    +members
    +grid: NicheGrid
  }
  class NicheGrid {
    +place(program) bool
    +elites()
  }
  class FeatureSpace {
    +intervals
    +niche_of(program)
    +recompute(values)
  }
  class Sampler {
    +sample(island) Parent, Inspirations
  }
  class PromptBuilder {
    +render(parent, inspirations, format)
  }
  class ModelRouter {
    +pick() model_id
  }
  class LLMClient {
    <<interface>>
    +complete(request) LLMResponse
  }
  class AnthropicClient
  class FakeLLMClient
  class ProposalApplier {
    +apply(parent, response) Child or Failure
  }
  class EvaluationScheduler {
    +submit(program)
    +reevaluate(program)
  }
  class ResourcePool {
    +acquire(needs)
    +release(needs)
  }
  class StageRunner {
    <<interface>>
    +run(program, stage) StageResult
  }
  class SubprocessRunner
  class DockerRunner
  class LLMJudgeRunner
  class BudgetTracker {
    +record_call(cost)
    +record_evaluation()
    +exhausted() bool
  }
  class RunStore {
    +write(...)
    +load()
  }

  Controller --> RunConfig
  Controller --> ProgramDatabase
  Controller --> Sampler
  Controller --> PromptBuilder
  Controller --> ModelRouter
  Controller --> ProposalApplier
  Controller --> EvaluationScheduler
  Controller --> BudgetTracker
  RunConfig --> ProblemSpec
  ProgramDatabase --> Island
  ProgramDatabase --> FeatureSpace
  ProgramDatabase --> RunStore
  Island --> NicheGrid
  Sampler --> ProgramDatabase
  ModelRouter --> LLMClient
  LLMClient <|.. AnthropicClient
  LLMClient <|.. FakeLLMClient
  EvaluationScheduler --> ResourcePool
  EvaluationScheduler --> StageRunner
  StageRunner <|.. SubprocessRunner
  StageRunner <|.. DockerRunner
  StageRunner <|.. LLMJudgeRunner
  LLMJudgeRunner --> LLMClient
  Program "1" --> "*" StageResult
  StageResult "1" --> "*" Score
```

---

## 18. CLI

| Command | Behavior |
|---|---|
| `evolver init <dir>` | Create a Problem skeleton: commented `problem.toml`, a Seed with one Evolve block, one example Stage script. |
| `evolver check <problem>` | Validate config; run the Seed through every Stage; print Scores, Feature values, timings and the projected cost per Proposal. No Proposals are made. Exit code ≠ 0 on any problem. |
| `evolver run <problem> [--runs-dir runs/] [--max-cost-usd X] [--max-evaluations N] [--no-dashboard]` | Start a Run. Budget flags override the config. |
| `evolver resume <run-dir> [budget flags] [--force]` | Continue a stopped or crashed Run (§11.3). |
| `evolver status <run-dir>` | One-shot summary: status, best Fitness and speedup, evaluations, cost, per-Island bests. |
| `evolver best <run-dir> [--out FILE] [--diff]` | Print or write the best Program; `--diff` shows a unified diff against the Seed. |
| `evolver report <run-dir>` | Write `report.html` (§19). |

The **dashboard** (on by default during `run`/`resume`) shows: best Fitness and speedup with a sparkline, evaluations and cost against budget, per-Island best and Niche occupancy, Resource usage, queue lengths, and the latest events.

---

## 19. Report

`report.html` is a single self-contained file (inline CSS, JavaScript and SVG, no network access needed) containing:

- Run summary: Problem, duration, evaluations by outcome, cost by model, best Program's Scores and speedup.
- Fitness over evaluations: best-so-far line per Island and overall; points for every evaluated Program.
- One Niche heatmap per Island (Elite Fitness per Niche), for the first two Features.
- The lineage of the best Program: each ancestor back to the Seed with its speedup, model and rationale.
- Diff from the Seed to the best Program.
- Failure breakdown: count of failures per Stage, and the most common Feedback lines.
- Model comparison: Proposals, success rate, improvements found, and cost per model.

---

## 20. Delivery phases

Each phase ends with a working, tested tool.

1. **Walking skeleton**: config loading and validation; Evolve block parsing; subprocess Stages and the Stage contract; Seed evaluation; `check`; one Island with a single Niche; SQLite Archive; `FakeLLMClient`; `run` end to end on a toy Problem.
2. **Real proposals**: `AnthropicClient` with caching and cost; model router; prompt builder and default template; Proposal parsing and application; duplicates; budget limits; `matmul-cpu`.
3. **Population**: Features and adaptive intervals; Niche grids; multiple Islands; Parent and Inspiration sampling; Migration.
4. **Measurement**: Resources and the scheduler; backpressure; Scores with uncertainty and the comparison rule; re-evaluation.
5. **Operations**: stop and resume; events log; dashboard; `status`, `best`, `report`.
6. **Extras**: Docker runner; LLM-judge Stages; Island resets; `matmul-cuda`.
