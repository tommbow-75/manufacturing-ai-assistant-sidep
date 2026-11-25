# syntax=docker/dockerfile:1
# Two images from one file (D12, D39); docker-compose.yml builds them.
#   target etl  python -m etl.load / ml.train / ml.select     requirements/core.txt
#   target api  the prediction API (uvicorn api.main:app)     requirements/api.txt (core + web server)
# No image holds data, models or secrets: data/raw, models/ and reports/ are mounted at run
# time, connection settings come from environment variables, and .dockerignore lets only
# the code and requirements in (never .env).
ARG PYTHON_IMAGE=python:3.11-slim

FROM ${PYTHON_IMAGE} AS core
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
# Not root. uid 1000 is the default WSL user, so files the ETL image writes into the
# mounted models/ and reports/ folders belong to you on the host.
RUN useradd --create-home --uid 1000 app
WORKDIR /app
COPY requirements/core.txt requirements/core.txt
RUN pip install -r requirements/core.txt

FROM core AS api-deps
COPY requirements/api.txt requirements/api.txt
RUN pip install -r requirements/api.txt

FROM core AS etl
COPY common/ common/
COPY etl/ etl/
COPY ml/ ml/
USER app
CMD ["python", "-m", "etl.load", "data/raw/ai4i2020.csv"]

FROM api-deps AS api
COPY common/ common/
# etl/validate.py holds the physical limits the API checks readings against.
COPY etl/ etl/
COPY ml/ ml/
COPY api/ api/
USER app
ENV MODEL_DIR=models
EXPOSE 8000
# Unhealthy while no model is loaded: /health answers 503 and urlopen raises.
# Checked every 2 s while starting, then every 30 s (fewer lines in the access log).
HEALTHCHECK --interval=30s --timeout=3s --start-period=30s --start-interval=2s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
