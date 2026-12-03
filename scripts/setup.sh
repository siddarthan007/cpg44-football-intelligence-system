#!/usr/bin/env bash
# Installs everything into the active Python environment and downloads the models.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

python - <<'PY'
import sys
if not (3, 10) <= sys.version_info[:2] <= (3, 12):
    sys.exit(f"Python 3.10 to 3.12 is needed, this is {sys.version.split()[0]}")
PY
command -v npm >/dev/null || { echo "Node 20 or newer is needed: https://nodejs.org"; exit 1; }

if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
  INDEX=https://download.pytorch.org/whl/cu128
else
  echo "No NVIDIA card found. The CPU version is installed; live video will be slow."
  INDEX=https://download.pytorch.org/whl/cpu
fi
pip install torch torchvision --index-url "$INDEX"
pip install -r requirements.txt
npm ci --prefix frontend
[[ -f .env ]] || cp .env.example .env
python scripts/get_models.py

python - <<'PY'
import torch
print("PyTorch", torch.__version__, torch.cuda.get_device_name(0) if torch.cuda.is_available() else "on the CPU")
PY
echo "Ready. Start the demo with: scripts/start_system.sh --demo"
