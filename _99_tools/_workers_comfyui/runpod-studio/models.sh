#!/usr/bin/env bash
set -Eeuo pipefail
m="${1:?model directory required}"
u=https://huggingface.co/Comfy-Org/MiniMax-Music-3/resolve/9e364ccd290a401561091fb441ed19cd7de92550
mkdir -p "$m"
exec 9>"$m/.gbr-download.lock"; flock 9
while read -r size hash path; do
  f="$m/$path"; mkdir -p "${f%/*}"
  if [[ -f "$f" && "$(stat -c %s "$f")" == "$size" ]] && printf '%s  %s\n' "$hash" "$f" | sha256sum -c --status; then continue; fi
  curl --fail --location --retry 5 --retry-delay 5 --connect-timeout 30 --speed-limit 32768 --speed-time 120 -o "$f.part" "$u/$path"
  [[ "$(stat -c %s "$f.part")" == "$size" ]]
  printf '%s  %s\n' "$hash" "$f.part" | sha256sum -c --status
  mv "$f.part" "$f"
done <<'MODELS'
9828345396 ab54b44bcc40ea49c44bd65fd86cade12adf1c5bd9a5aba63f0c68f438554d2d diffusion_models/minimax_music3_dit_fp32.safetensors
18472478038 9805d045978ce917cd1e6327b5cd8b85df1a46e4c69b61c9acf3eb29891c3958 text_encoders/minimax_music3_text_encoder_bf16.safetensors
216696128 2a32155b769be01445fcc2a8663b910fc9e1751e18dc1c3ec528064512d9ef0c vae/minimax_music3_dav.safetensors
MODELS
