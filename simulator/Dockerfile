# Build from the repository root:  docker build -f simulator/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    SCA_REGISTRY=/app/shared/registry.json
WORKDIR /app

COPY simulator/pyproject.toml simulator/
COPY simulator/sca_sim simulator/sca_sim
RUN pip install ./simulator

COPY shared shared

# Runs as root on purpose: it writes generated history into the ./data bind mount,
# which on Linux hosts belongs to your user, not to a container user.
RUN mkdir -p /data

CMD ["sca-sim", "run", "--scenario", "storm-day", "--mqtt-host", "mqtt"]
