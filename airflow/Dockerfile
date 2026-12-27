# Airflow image that can run the whole daily pipeline itself (see dags/kse_daily_forecast.py).
# Built by docker compose (docker-compose.yml, service x-airflow-common); context = repo root.
#
# Why two separate virtual environments instead of installing everything into Airflow's Python:
# Airflow, our forecast package (pandas, torch, xgboost) and dbt each pin many libraries, and
# mixing them in one environment easily breaks one of them. A venv per tool keeps them apart, and
# Airflow only calls their command lines (/opt/venvs/kse/bin/python -m kse_forecast ...,
# /opt/venvs/dbt/bin/dbt ...).
#
# Why not run the existing kse-forecast / kse-dbt images from Airflow (DockerOperator): that needs
# the Docker socket mounted into Airflow, which gives Airflow (and any code in a DAG) full control
# over Docker on this PC. A slightly bigger image is the safer trade-off for a home computer.
FROM apache/airflow:3.4.1-python3.12

USER root
RUN mkdir -p /opt/venvs /opt/kse /opt/dbt /gcloud && chown airflow:0 /opt/venvs /opt/kse /opt/dbt
USER airflow

# pip inside the venvs, without the image's pip cache (smaller image).
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# 1) Forecast package: the same packages and pinned versions as the forecast image (../Dockerfile),
#    plus google-cloud-bigquery for "load-bq". CPU-only torch (no GPU in Docker).
COPY --chown=airflow:0 requirements.txt /opt/kse/requirements.txt
RUN python -m venv /opt/venvs/kse \
 && /opt/venvs/kse/bin/pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu \
 && /opt/venvs/kse/bin/pip install -c /opt/kse/requirements.txt \
        requests pandas pyarrow holidays scikit-learn xgboost google-cloud-bigquery

# 2) dbt, with the versions from dbt/requirements.txt (extra build context "dbt" in compose).
COPY --from=dbt requirements.txt /opt/dbt/requirements.txt
RUN python -m venv /opt/venvs/dbt && /opt/venvs/dbt/bin/pip install -r /opt/dbt/requirements.txt

# 3) Our code. Editable install on purpose, as in the forecast image: config.py looks for data/
#    next to the code (/opt/kse/data), and compose mounts the project's data/ folder there.
COPY --chown=airflow:0 pyproject.toml README.md LICENSE /opt/kse/
COPY --chown=airflow:0 src /opt/kse/src
RUN /opt/venvs/kse/bin/pip install --no-deps -e /opt/kse
