#!/bin/bash
# List pending proposal requests as "PROB ID" lines for a queue root (default queue/ckpt1b).
Q=${1:-queue/ckpt1b}
for d in $Q/*/pending; do p=$(basename $(dirname $d)); for f in $d/*.json; do [ -e "$f" ] || continue; id=$(basename $f .json); [ -e $Q/$p/done/$id.txt ] || echo "$p $id"; done; done
