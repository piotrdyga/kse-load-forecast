# Image of the website (FastAPI). Built from the web/ folder:
#   locally:  docker compose --profile web up --build web   ->  http://localhost:8000
#   in cloud: gcloud builds submit web --tag europe-west1-docker.pkg.dev/kse-load-forecast/kse/web:latest
# No credentials in the image: locally the gcloud login file is mounted read-only at run time,
# in Cloud Run the service runs as its own read-only service account (metadata server).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY kse_web ./kse_web

RUN useradd --create-home --uid 1000 app
USER app

# Cloud Run sets PORT (8080); one process is enough at max one instance and tiny traffic.
CMD ["sh", "-c", "exec uvicorn kse_web.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'"]
