---
tab: Music Workflow
title: ComfyUI generation workflow
order: 4
---

A musical performance begins with independently versioned lyrics and a caption. The caption supplies the musical direction — including style, voices, instrumentation and production — while the lyrics determine the words.

Cloud Studio freezes the selected revisions and generation settings for each take, then assigns the work to an available ComfyUI worker. MiniMax Music 3 encodes the two text inputs, a diffusion transformer refines seeded noise using that conditioning, and an audio decoder turns the finished representation into sound.

Every recording retains its generation identity, parameters and available hardware timings. People then listen, score, select and prepare the recording. The original generation is distinct from the final edited release.

The [production guide](../../how-its-made/#generation/comfy) includes an interactive annotated model graph, controlled listening comparisons and the later production stages.
