# Build context: repo root (needs packages/anshin_core).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore

WORKDIR /app

# 1. service dependencies (layer cached unless pyproject changes)
COPY services/api/pyproject.toml /app/pyproject.toml
RUN python -c "import tomllib;print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/req.txt \
    && pip install -r /tmp/req.txt

# 2. shared engine (+ fastembed for local RAG embeddings)
COPY packages/anshin_core /packages/anshin_core
RUN pip install "/packages/anshin_core[rag]"

# 3. service code
COPY services/api /app

EXPOSE 8000
CMD ["sh", "/app/start.sh"]
