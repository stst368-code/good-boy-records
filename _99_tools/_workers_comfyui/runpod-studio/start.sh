#!/usr/bin/env bash
set -Eeuo pipefail
: "${GBR_STUDIO_URL:?Set GBR_STUDIO_URL}"
: "${RUNPOD_POD_ID:?RunPod must supply its unique pod ID}"
[[ "$RUNPOD_POD_ID" =~ ^[A-Za-z0-9_-]{1,80}$ ]]
dir="$(dirname "$0")"
work="${RP_WORKSPACE:-/workspace}/gbr-studio"
mkdir -p "$work/pods/$RUNPOD_POD_ID"
export GBR_DEVICE_PATH="$work/pods/$RUNPOD_POD_ID/device.json"
export HF_HOME="$work/alignment-models/huggingface"
export TORCH_HOME="$work/alignment-models/torch"
export GBR_CACHE_PATH="$work/pods/$RUNPOD_POD_ID/cache"
models=/opt/ComfyUI/models
if [[ ! -f "$models/diffusion_models/minimax_music3_dit_fp32.safetensors" ]]; then
  models="$work/models"
fi
models="${GBR_MODEL_DIR:-$models}"
mkdir -p "$models"
if [[ "${GBR_INSTALL_MUSIC_MODELS:-true}" == true ]]; then bash "$dir/models.sh" "$models"; fi
mkdir -p "${models%/models}/custom_nodes/gbr_bridge"
cp "$dir/../gbr_bridge.py" "${models%/models}/custom_nodes/gbr_bridge/__init__.py"
# Restrict ComfyUI to loopback; Studio dispatches through this agent, not a public GPU endpoint.
python /opt/ComfyUI/main.py --base-directory "${models%/models}" --listen 127.0.0.1 --port 8188 --disable-all-custom-nodes --whitelist-custom-nodes gbr_bridge --disable-partner-nodes --preview-method none &
comfy=$!
trap 'kill "$comfy" "${agent:-}" 2>/dev/null || true' EXIT
for i in $(seq 1 180); do
  kill -0 "$comfy"
  if curl -fsS http://127.0.0.1:8188/system_stats >/dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS http://127.0.0.1:8188/system_stats >/dev/null
alignment_libs="$(find /opt/gbr/_99_tools/_workers_processing/.venv -path '*/nvidia/*/lib' -type d -print | paste -sd: -)"
GBR_ALIGNMENT_LD_LIBRARY_PATH="$alignment_libs" python "$dir/agent.py" &
agent=$!
wait -n "$comfy" "$agent"
