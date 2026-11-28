# Build context: repo root. Keyword rules come from anshin_core (always on).
FROM python:3.11-slim

ARG INSTALL_ML=false
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore

WORKDIR /app
COPY services/safety/pyproject.toml /app/pyproject.toml
RUN python -c "import tomllib;print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/req.txt \
    && pip install -r /tmp/req.txt \
    && if [ "$INSTALL_ML" = "true" ]; then \
         pip install --index-url https://download.pytorch.org/whl/cpu torch && \
         pip install "transformers>=4.44" "sentencepiece>=0.2"; \
       fi

COPY packages/anshin_core /packages/anshin_core
RUN pip install /packages/anshin_core
COPY services/safety /app

EXPOSE 8100
CMD ["uvicorn", "safety.main:app", "--host", "0.0.0.0", "--port", "8100"]
