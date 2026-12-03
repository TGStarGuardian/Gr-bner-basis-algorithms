# Evolver runs on one machine; remote hardware is reached by Stage commands

Evolver itself has no remote workers. When a target needs hardware elsewhere (a TPU, a cluster, a lab FPGA), the Stage command reaches it, for example by submitting a job and waiting for the result. In return, Evolver must treat any Stage as potentially hours long: every evaluation is asynchronous and persisted in SQLite, so a stopped or crashed Run resumes without losing work in flight.
