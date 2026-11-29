# Build context: repo root. Keyword rules come from anshin_core (always on).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore

WORKDIR /app
COPY services/safety/pyproject.toml /app/pyproject.toml
RUN python -c "import tomllib;print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/req.txt \
    && pip install -r /tmp/req.txt

COPY packages/anshin_core /packages/anshin_core
# [rag]: fastembed (ONNX) for the multilingual-e5-small classifier (DECISIONS #29)
RUN pip install "/packages/anshin_core[rag]"
COPY services/safety /app

EXPOSE 8100
CMD ["uvicorn", "safety.main:app", "--host", "0.0.0.0", "--port", "8100"]
