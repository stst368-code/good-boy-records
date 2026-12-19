# GBR Studio dedicated RunPod music worker

This is a separate image from mm3rp. It uses the mm3rp CUDA/PyTorch base and its pinned MiniMax Music 3 fp32 DiT, bf16 text encoder and DAV VAE weights. ComfyUI is private on loopback; GBR cloud owns the queue and uploads completed recordings directly to R2.

## Build and template

The GitHub Actions workflow publishes the image to `ghcr.io/stst368-code/gbr-studio-worker:latest` and a commit-specific tag. Wait for the image build to finish. If the GHCR package is private, configure RunPod's registry authentication; do not put a personal access token in the image.

Create a **Pod** template, not Serverless, with:

- Image: `ghcr.io/stst368-code/gbr-studio-worker:latest` (pin a tested commit for production).
- Container disk: at least 30 GB for the base image and temporary files; increase if using baked weights.
- Volume: preferably 60 GB at `/workspace` for the approximately 28.5 GB model files and take cache.
- No public HTTP ports required. The worker and ComfyUI communicate over loopback.
- Environment: `GBR_STUDIO_URL` set to the deployed Studio origin from Workers → Pairing.
- Environment: `GBR_RUNPOD_TOKEN` from Workers → Pairing → Generate / rotate RunPod token, preferably supplied through a RunPod secret.
- Leave start command unchanged.

At first boot, missing models are fetched and verified against the original mm3rp SHA-256 digests. The volume caches them for subsequent starts. To bake the model weights into the image instead, build with `--build-arg BAKE_MODELS=true` using a builder with sufficient disk. The default CI deliberately does not pull 28.5 GB of weights on every code update.

Every pod is enrolled as `RunPod-<RUNPOD_POD_ID>`. The enrolment key can only create dedicated music worker accounts; their individual tokens are scoped to music claim/progress/completion and object upload. The token is never included in the image. Rotating it prevents new pods from enrolling with the previous key; revoke a paired device separately to stop it. A restarted pod reuses its own saved identity, never Dorne's identity. A new pod has its own identity directory even if it shares a volume.

The build does not provision GPUs or start paid pods. Test one A40 before enabling wider dispatch. Shut down with RunPod when idle.
