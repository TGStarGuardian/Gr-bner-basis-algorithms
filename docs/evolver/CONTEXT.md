# Evolver

An offline, single-user tool that improves the speed of a piece of code by evolving it: an LLM proposes changes, an evaluator measures them, and a database of past attempts guides the next proposal. Modeled on DeepMind's AlphaEvolve.

## Language

### Setup

**Problem**:
Everything the user supplies to start a Run: the initial program, the Evaluator, and the configuration.
_Avoid_: Task, job, experiment

**Run**:
One execution of the evolutionary loop on one Problem, with its own run directory and Program database.
_Avoid_: Session, experiment

**Evolve block**:
A region of the source marked with `EVOLVE-BLOCK-START` / `EVOLVE-BLOCK-END` that the LLM may change; everything outside it is fixed.
_Avoid_: Mutable region, editable section

### Programs

**Program**:
One complete version of the source, identified by id, together with how it was produced and how it scored.
_Avoid_: Solution, candidate, individual

**Seed**:
The Program the user supplies to start a Run; every Island begins from it, and speedups are measured against it.
_Avoid_: Baseline, initial solution

**Parent**:
The Program whose code a proposal modifies.

**Inspiration**:
A Program shown to the LLM for reference alongside the Parent, but not modified.
_Avoid_: Example, exemplar

**Child**:
The Program produced by applying an LLM proposal to a Parent.
_Avoid_: Offspring, mutant

**Proposal**:
What the LLM returns for one Parent: either edits to the Parent's Evolve blocks or a full rewrite of one; applying it yields a Child.
_Avoid_: Diff, completion, mutation

**Background**:
Reference material the user supplies with a Problem (papers, hardware guides, API docs) that is shown to the LLM.
_Avoid_: Context, docs

### Measurement

**Evaluator**:
The user-supplied, ordered list of Stages that together check a Program's correctness and measure its performance.
_Avoid_: Judge, grader, test harness

**Stage**:
One step of the Evaluator: an external command, run on one Program, that passes or fails and may report Scores and Feedback. A Program reaches a Stage only by passing every earlier one.
_Avoid_: Step, phase, test

**Score**:
One named number reported by a Stage for a Program (for example, median latency), optionally with its uncertainty.
_Avoid_: Metric value, result

**Feedback**:
Free text a Stage reports about a Program (an error, a profiler summary, a judge's critique), shown to the LLM in later prompts.
_Avoid_: Logs, output

**Resource**:
A named, limited capacity that Stages declare they need (a benchmarking CPU, a GPU, an FPGA board, a cluster job quota); no more Stages run on it at once than its capacity allows.
_Avoid_: Slot, device, worker

**Fitness**:
The single number, derived from a Program's Scores, that decides which of two Programs is better. Only correct Programs have a Fitness.
_Avoid_: Reward, objective value

**Feature**:
A property of a Program used to place it in a Niche, chosen to keep the population diverse rather than to rank it.
_Avoid_: Behavior descriptor, dimension

### Population

**Niche**:
One region of an Island's grid: a combination of one value range per Feature. It holds at most one Elite.
_Avoid_: Bin, cell, bucket

**Elite**:
The Program currently holding a Niche.
_Avoid_: Champion, best

**Island**:
An independent sub-population with its own grid of Niches; a Child always joins its Parent's Island.
_Avoid_: Deme, population, shard

**Migration**:
Copying Elites from one Island to the next, so good ideas spread between Islands.

**Archive**:
The full record of every Program in a Run, including failed ones.
_Avoid_: History, log
