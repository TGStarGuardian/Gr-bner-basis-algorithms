# The Evaluator is a black-box command

Evolver never parses, compiles or runs the evolved code itself. It treats the source as text and invokes the user's Evaluator as an external command that reports Scores. This makes Evolver independent of the target language and of the hardware the code runs on (CPU, GPU, TPU, FPGA, a cluster): reaching that hardware is the Evaluator's job. The cost is that language-aware features (for example AST-based complexity) are optional extras with a plain-text fallback.
