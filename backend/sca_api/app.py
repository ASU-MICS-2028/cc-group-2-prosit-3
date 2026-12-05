"""SmartCity Accra API (data contract §6).

Local:   AUTH_MODE=dev DATABASE_URL=... uv run uvicorn sca_api.app:create_app --factory
Lambda:  handler = sca_api.app.handler (API Gateway HTTP API, via Mangum)
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from psycopg_pool import ConnectionPool

from . import errors
from .auth import CognitoVerifier
from .identity import CognitoIdentityProvider, NoIdentityProvider
from .routes import admin, field, public, read, workflow
from .settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(
        title="SmartCity Accra API",
        version="0.1.0",
        description="All sensor data is simulated. See docs/data-contract.md.",
        docs_url="/api/v1/docs",
        openapi_url="/api/v1/openapi.json",
    )
    app.state.settings = settings
    app.state.pool = ConnectionPool(settings.database_url, min_size=1, max_size=4, open=True)
    app.state.verifier = (
        CognitoVerifier(settings.cognito_region, settings.cognito_user_pool_id, settings.cognito_client_id)
        if settings.auth_mode == "cognito"
        else None
    )
    app.state.identity = (
        CognitoIdentityProvider(settings.cognito_user_pool_id, settings.cognito_region)
        if settings.auth_mode == "cognito"
        else NoIdentityProvider()
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type", "X-Device-Id"],
    )
    errors.install(app)
    app.include_router(read.router, prefix="/api/v1")
    app.include_router(workflow.router, prefix="/api/v1")
    app.include_router(field.router, prefix="/api/v1")
    app.include_router(admin.router, prefix="/api/v1")
    app.include_router(public.router, prefix="/api/v1")

    @app.get("/api/v1/health", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


_lambda_handler = None


def handler(event, context):  # pragma: no cover - AWS entry point
    """Lambda entry point. The app and its DB pool are built once per container and reused."""
    global _lambda_handler
    if _lambda_handler is None:
        from mangum import Mangum

        _lambda_handler = Mangum(create_app(), lifespan="off")
    return _lambda_handler(event, context)
