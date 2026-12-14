# Build from the repository root:  docker build -f backend/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    SCA_REGISTRY=/app/shared/registry.json
WORKDIR /app

COPY backend/pyproject.toml backend/
COPY backend/sca_backend backend/sca_backend
RUN pip install "./backend[aws]"

COPY shared shared

# run as an unprivileged user
RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000
CMD ["sca-backend", "api"]
