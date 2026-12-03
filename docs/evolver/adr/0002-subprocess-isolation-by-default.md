# Subprocess isolation by default, Docker optional

LLM-written code runs on the user's own machine. By default each evaluation runs as a subprocess in a fresh temporary working directory, with a timeout and OS resource limits; this adds no measurable timing overhead and needs no setup. A Docker backend is available when network or file-system isolation is wanted. Running untrusted code without a container is a known, accepted risk for a single-user offline tool, not an oversight.
