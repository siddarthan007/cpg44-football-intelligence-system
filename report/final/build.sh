#!/bin/bash
# Builds CPG44_Final_Report_2026.pdf from the .tex sources.
cd "$(dirname "$0")" || exit 1
python3 make_references.py || exit 1
mkdir -p build
TEX="$(command -v tectonic || echo "$HOME/miniconda3/envs/soccer/bin/tectonic")"
"$TEX" --outdir build --keep-logs main.tex && cp build/main.pdf CPG44_Final_Report_2026.pdf && echo "CPG44_Final_Report_2026.pdf"
