# GBR Studio dedicated RunPod Studio worker

This is a separate image from mm3rp. It uses the mm3rp CUDA/PyTorch base and its pinned MiniMax Music 3 fp32 DiT, bf16 text encoder and DAV VAE weights. ComfyUI is private on loopback; GBR cloud owns the queue and uploads completed recordings directly to R2.

## Build and template

The GitHub Actions workflow publishes the image to `ghcr.io/stst368-code/gbr-studio-worker:latest` and a commit-specific tag. Wait for the image build to finish. If the GHCR package is private, configure RunPod's registry authentication; do not put a personal access token in the image.

Create a **Pod** template, not Serverless, with:

- Image: `ghcr.io/stst368-code/gbr-studio-worker:latest` (pin a tested commit for production).
- Container disk: at least 45 GB for the base image, isolated alignment runtime and temporary files; increase if using baked weights.
- Volume: preferably 80 GB at `/workspace` for the approximately 28.5 GB model files and take cache.
- No public HTTP ports required. The worker and ComfyUI communicate over loopback.
- Environment: `GBR_STUDIO_URL` set to the deployed Studio origin from Workers → Pairing.
- Environment: `GBR_STUDIO_TOKEN` from Workers → Pairing → Generate / rotate RunPod token, preferably supplied through a RunPod secret.
- Leave start command unchanged.

At first boot, missing models are fetched and verified against the original mm3rp SHA-256 digests. The volume caches them for subsequent starts. To bake the model weights into the image instead, build with `--build-arg BAKE_MODELS=true` using a builder with sufficient disk. The default CI deliberately does not pull 28.5 GB of weights on every code update.

Every pod is enrolled as `RunPod-<RUNPOD_POD_ID>`. The enrolment key can only create dedicated worker accounts; their individual tokens are scoped to music and supported processing claim/progress/completion, leased recording downloads and object upload. The token is never included in the image. Rotating it prevents new pods from enrolling with the previous key; revoke a paired device separately to stop it. A restarted pod reuses its own saved identity, never Dorne's identity. A new pod has its own identity directory even if it shares a volume.

Demucs and WhisperX run from an isolated CUDA 12.8 environment; model downloads on the first alignment are cached in the volume. Music, image, video, audio rendering and alignment jobs share mutually exclusive cloud leases, and the worker frees cached ComfyUI models before alignment. Existing pod identities remain valid. The old GBR_RUNPOD_TOKEN environment variable is accepted as a fallback.

The build does not provision GPUs or start paid pods. Test one A40 before enabling wider dispatch. Shut down with RunPod when idle.

## Optional image and video capabilities

The image ships with the built-in Wan 2.2 animation workflow and a checkpoint-based image generation workflow, but not their weight files. Add compatible files to the persistent ComfyUI models directory and register names/aliases in Settings → Worker Parameters. Only workers with the required nodes and installed checkpoints advertise generation support. Set `GBR_INSTALL_MUSIC_MODELS=false` for a non-music pod, and optionally `GBR_MODEL_DIR=/workspace/gbr-studio/models` (must end in /models). Restart existing pods on the new image: older music workers cannot safely finish jobs with VAE metadata.
