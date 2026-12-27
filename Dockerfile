# Image with everything needed to run the day-ahead forecast (python -m kse_forecast forecast).
# Build and run: docker compose up --build   (see docker-compose.yml)
#
# python:3.12-slim = official Python on a small Debian Linux; 3.12 is the version declared in
# pyproject.toml and tested in CI.
FROM python:3.12-slim

# PYTHONUNBUFFERED: logs appear in `docker compose` output immediately, not in chunks.
# PYTHONDONTWRITEBYTECODE: no __pycache__ files inside the container.
# PIP_NO_CACHE_DIR: pip does not keep downloaded wheels, so the image is smaller.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first, code later: Docker caches each step, so after a code change only the last
# steps are rebuilt and the slow download of torch/xgboost is reused.
COPY requirements.txt .

# 1) CPU-only torch (~200 MB instead of ~2 GB with CUDA); the container has no GPU.
# 2) Only the runtime packages the forecast imports. "-c requirements.txt" takes their pinned
#    versions from requirements.txt (single source of truth), while notebooks, optuna, pytest
#    and ruff stay out of the image.
RUN pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu \
 && pip install -c requirements.txt requests pandas pyarrow holidays scikit-learn xgboost

# 3) MLflow client (experiment log, optional: the forecast also runs without it). Lightweight
#    "skinny" package: no server or UI, those run in the separate "mlflow" container.
COPY requirements-mlflow.txt .
RUN pip install -c requirements.txt -r requirements-mlflow.txt

COPY pyproject.toml README.md LICENSE ./
COPY src ./src

# Editable install on purpose: config.py finds the data folder relative to the source code
# (src/kse_forecast -> /app), so data lands in /app/data, which docker-compose mounts from the host.
RUN pip install --no-deps -e .

# Run as a normal user, not root (good practice: a bug in the code cannot change the system).
RUN useradd --create-home --uid 1000 app && mkdir -p /app/data && chown app:app /app/data
USER app

# "kse_forecast forecast" by default; other commands can be passed after the image name, e.g.
#   docker compose run --rm forecast update-data
ENTRYPOINT ["python", "-m", "kse_forecast"]
CMD ["forecast"]
