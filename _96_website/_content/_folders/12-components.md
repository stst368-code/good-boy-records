---
tab: Tech
title: The tools and tech used
order: 3
---

> Good Boy Records uses ComfyUI to generate music. It can run on the studio GPU or on a cloud GPU with the same workflow and model files.

Below is an overview of the tools, models and technologies used to build the
workflow, design the music, set up this website and construct its contents.

### Languages

- [Python](https://www.python.org/) : it's the basis of most AI/ML coding and one of the top choices for data analytics pipelines

### Software

- [ComfyUI](https://github.com/comfy-org/comfyui) : the node-based engine that connects text encoding, diffusion sampling and audio decoding.
    - **Custom Nodes**
        - [KJ Nodes](https://github.com/kijai/ComfyUI-KJNodes)

### AI

- [ACE-Step 1.5](https://github.com/ace-step/ACE-Step-1.5)

- [MiniMax Music 3](https://github.com/MiniMax-AI/MiniMax-Music3) : the main music-generation model used in the current workflow. The following model files are examples of available checkpoints.
    - **Text Encoders**
        - [minimax_music3_text_encoder_bf16.safetensors](https://huggingface.co/Comfy-Org/MiniMax-Music-3/blob/main/text_encoders/minimax_music3_text_encoder_bf16.safetensors)
        - [minimax_music3_text_encoder_pruned_bf16.safetensors](https://huggingface.co/Comfy-Org/MiniMax-Music-3/blob/main/text_encoders/minimax_music3_text_encoder_pruned_bf16.safetensors)
        - [minimax_music3_text_encoder_pruned_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/MiniMax-Music-3/blob/main/text_encoders/minimax_music3_text_encoder_pruned_int8_convrot.safetensors)
    - **Diffusion Transformers**
        - [minimax_music3_dit_fp16.safetensors](https://huggingface.co/Comfy-Org/MiniMax-Music-3/blob/main/diffusion_models/minimax_music3_dit_fp16.safetensors)
        - [minimax_music3_dit_fp32.safetensors](https://huggingface.co/Comfy-Org/MiniMax-Music-3/blob/main/diffusion_models/minimax_music3_dit_fp32.safetensors)
        - [minimax_music3_dit_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/MiniMax-Music-3/blob/main/diffusion_models/minimax_music3_dit_int8_convrot.safetensors)
    - **VAE**
        - [minimax_music3_dav.safetensors](https://huggingface.co/Comfy-Org/MiniMax-Music-3/blob/main/vae/minimax_music3_dav.safetensors)

- [Demucs](https://github.com/adefossez/demucs) : splits audio tracks into vocals and instrumentation, the first stage of automating the time-sync of lyrics

- [WhisperX](https://github.com/m-bain/whisperx) : speech recognition and time alignment used with separated vocals and the intended lyrics. Its estimates are checked by a person before publication.
    - [faster-whisper-large-v3](https://huggingface.co/Systran/faster-whisper-large-v3)

### Services

- [RunPod](https://www.runpod.io/) : rented compute for larger models and parallel generation or processing tasks.

- [GitHub Pages](https://pages.github.com/) : hosts the public player and documentation.
- [Cloudflare D1](https://developers.cloudflare.com/d1/) : shared Studio records and version history.
- [Cloudflare R2](https://developers.cloudflare.com/r2/) : audio, artwork and public release assets.
- [FFmpeg](https://ffmpeg.org/) : audio and video processing and export.

### How these fit together

The [interactive production guide](../../how-its-made/) connects the tools to each stage of making a record, with deeper explanations of the generation graph, alignment and production timeline.
