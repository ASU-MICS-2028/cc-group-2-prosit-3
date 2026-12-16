# Build from the repository root:  docker build -f ml/Dockerfile .
FROM python:3.12-slim

# LightGBM needs the OpenMP runtime
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    SCA_REGISTRY=/app/shared/registry.json SCA_MODELS=/app/ml/artifacts
WORKDIR /app

# the worker uses the backend's workflow code and the simulator (digital twin, forecast errors)
COPY backend/pyproject.toml backend/
COPY backend/sca_backend backend/sca_backend
COPY simulator/pyproject.toml simulator/
COPY simulator/sca_sim simulator/sca_sim
COPY ml/pyproject.toml ml/
COPY ml/sca_ml ml/sca_ml
# the MapReduce batch jobs (pure Python) run in this image too: `make batch`
COPY mapreduce/pyproject.toml mapreduce/
COPY mapreduce/sca_mr mapreduce/sca_mr
RUN pip install ./backend ./simulator ./ml ./mapreduce

COPY shared shared
COPY ml/artifacts ml/artifacts

CMD ["sca-ml", "worker"]
