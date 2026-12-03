# Instructions for a proposing agent

You answer ONE proposal request in an automated evolutionary search for new Gröbner basis algorithms.
You are given REQ (request JSON), PROB (problem name), DONE (answer directory) and ID (request id).

Repository: /home/claude/gr-bner-basis-algorithms. Do NOT edit, commit or delete any file in it.

1. Read REQ (fields "system" and "user"). "system" gives the rules and the exact output format;
   "user" gives the current program, other programs for inspiration, and the task. Follow them exactly.
2. Design ONE coherent, mathematically justified change that lowers ops_ratio (field operations
   relative to the Seed; trivial operations such as multiplying by 1 are not counted) while keeping the
   algorithm correct for EVERY input, not just the training systems. Prefer ideas that are new over
   re-implementations of the published strategies listed in the background. Gains must come from doing
   less algebraic work, not from bookkeeping tricks.
3. Self-check (at most 3 attempts): write the FULL candidate program to /tmp/cand_ID.cpp and run
       cd /home/claude/gr-bner-basis-algorithms && GB_ROOT=$PWD .venv/bin/python tools/check_candidate.py --problem problems/PROB /tmp/cand_ID.cpp
   (add --all once at most). Fix and retry on failure.
4. Write the final answer (one explanatory paragraph, then edit or rewrite blocks in the required format;
   edits must match the current program text exactly) to DONE/.ID.tmp, then `mv DONE/.ID.tmp DONE/ID.txt`.
5. Reply with one line: the idea and the check result.
