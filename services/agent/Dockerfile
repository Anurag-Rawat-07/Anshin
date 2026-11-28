# Build context: repo root (needs packages/anshin_core).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore

WORKDIR /app
COPY services/agent/pyproject.toml /app/pyproject.toml
RUN python -c "import tomllib;print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/req.txt \
    && pip install -r /tmp/req.txt

COPY packages/anshin_core /packages/anshin_core
RUN pip install /packages/anshin_core
COPY services/agent /app

CMD ["python", "-m", "agent.worker"]
