FROM python:3.12-slim AS base
RUN apt-get update && apt-get install -y --no-install-recommends ngspice && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
ENV GF180_MODELS=/models SIM_DB=/data/sim.db PYTHONUNBUFFERED=1
RUN useradd --create-home sim && mkdir /data && chown sim /data

FROM base AS test
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests tests
USER sim
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS run
USER sim
EXPOSE 8000
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
