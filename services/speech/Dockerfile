# Local speech service. CPU only. Models are NOT baked in: they download on first start
# into the `speech_models` volume (mounted at /models), so the image stays small-ish.
FROM python:3.11-slim

ARG INSTALL_PARLER=false
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore \
    MODELS_DIR=/models HF_HOME=/models/hf

WORKDIR /app
COPY pyproject.toml /app/pyproject.toml
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch \
    && python -c "import tomllib;print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/req.txt \
    && pip install -r /tmp/req.txt \
    && if [ "$INSTALL_PARLER" = "true" ]; then \
         apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* && \
         pip install "parler-tts @ git+https://github.com/huggingface/parler-tts.git"; \
       fi

COPY speech /app/speech

EXPOSE 8001
CMD ["uvicorn", "speech.main:app", "--host", "0.0.0.0", "--port", "8001"]
