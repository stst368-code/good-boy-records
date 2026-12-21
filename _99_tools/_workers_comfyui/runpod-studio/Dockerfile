FROM runpod/pytorch:2.1.0-cu1290-torch2130-ubuntu2404
ARG COMFYUI_VERSION=v0.45.0
RUN apt-get update && apt-get install -y --no-install-recommends git curl ffmpeg libsndfile1 util-linux fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 --branch "${COMFYUI_VERSION}" https://github.com/Comfy-Org/ComfyUI.git /opt/ComfyUI && python -m pip install --no-cache-dir -r /opt/ComfyUI/requirements.txt
RUN python -m pip install --no-cache-dir fastapi pydantic PyYAML mutagen soundfile numpy requests psutil cmudict pyphen Pillow scipy pyloudnorm
WORKDIR /opt/gbr
# Only source trees; no database, recordings, runtime credentials or local configs.
COPY _gbr_*.py ./
COPY _gbr_censor_words.json ./
COPY _99_tools/_censorship/_data/ _99_tools/_censorship/_data/
RUN python -c "from _gbr_censorship import baseline; assert baseline()['entries']"
COPY _97_app/_gbr_cloud/ _97_app/_gbr_cloud/
COPY _02_generation/_gbr_generation/ _02_generation/_gbr_generation/
COPY _03_review/_generation_review/_review/ _03_review/_generation_review/_review/
COPY _04_preparation/_gbr_preparation/ _04_preparation/_gbr_preparation/
COPY _04_preparation/_workflows/albumcoveranimator2.json _04_preparation/_workflows/albumcoveranimator2.json
COPY _98_database/_gbr_database/ _98_database/_gbr_database/
COPY _99_tools/_workers_infdit/_gbr_worker/ _99_tools/_workers_infdit/_gbr_worker/
COPY _99_tools/_workers_processing/ _99_tools/_workers_processing/
RUN PIP_NO_CACHE_DIR=1 python _99_tools/_workers_processing/setup_worker.py --cuda cu128
COPY _99_tools/_workers_comfyui/ _99_tools/_workers_comfyui/
ENV PYTHONPATH=/opt/gbr:/opt/gbr/_97_app:/opt/gbr/_04_preparation:/opt/gbr/_98_database
ARG BAKE_MODELS=false
RUN if [ "$BAKE_MODELS" = true ]; then bash _99_tools/_workers_comfyui/runpod-studio/models.sh /opt/ComfyUI/models; fi
ENTRYPOINT ["bash","/opt/gbr/_99_tools/_workers_comfyui/runpod-studio/start.sh"]
