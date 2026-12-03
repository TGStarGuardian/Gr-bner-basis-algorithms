# Evaluator Stages are declared in the Problem config, not hidden in one command

The Evaluator is an ordered list of Stages declared in the Problem config, each with its own command, timeout, Resources and pass condition, rather than one command that runs everything internally. Evolver runs the Stages in order and stops at the first failure. This lets Evolver skip expensive Stages (FPGA synthesis, cluster runs) for Programs that fail cheap ones, schedule each Stage on its own Resources, and tell the LLM exactly which Stage failed. LLM-judged qualities are just another kind of Stage.
