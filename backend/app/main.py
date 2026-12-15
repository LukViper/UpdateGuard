from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.v1.routes import router
from app.core.config import Settings, docs_enabled, get_settings, validate_settings
from app.core.logging import configure_logging
from app.db.session import init_engine, session_scope
from app.scheduler import Scheduler
from app.services.jobs import JobManager

log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, pipeline_factory=None, start_scheduler: bool | None = None) -> FastAPI:
    settings = settings or get_settings()
    validate_settings(settings)
    configure_logging(settings.log_level)
    show_docs = docs_enabled(settings)

    def default_pipeline():
        from app.services.pipeline import Pipeline

        return Pipeline(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        init_engine(settings.database_url)
        if settings.run_migrations_on_startup:
            from app.db.migrate import upgrade

            upgrade(settings.database_url)
        with session_scope() as db:
            from app.services.community.collectors import default_collectors
            from app.services.pipeline import seed_reference_data

            seed_reference_data(db, default_collectors(settings))
        app.state.jobs = JobManager(
            pipeline_factory or default_pipeline,
            workers=settings.job_workers,
            max_active=settings.max_active_jobs,
        )
        scheduler = None
        if settings.scheduler_enabled if start_scheduler is None else start_scheduler:
            scheduler = Scheduler(settings, app.state.jobs)
            scheduler.start()
        log.info("UpdateGuard backend %s ready (network %s)", __version__, "enabled" if settings.network_enabled else "disabled")
        yield
        if scheduler:
            scheduler.stop()
        app.state.jobs.shutdown()

    app = FastAPI(
        title="UpdateGuard API",
        version=__version__,
        description="Update intelligence and risk assessment. Advisory only: this service never installs or modifies anything.",
        lifespan=lifespan,
        docs_url="/docs" if show_docs else None,
        redoc_url="/redoc" if show_docs else None,
        openapi_url="/openapi.json" if show_docs else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Admin-Token"],
    )
    app.include_router(router)

    @app.get("/health", tags=["system"])
    def health():
        return {"status": "ok", "version": __version__, "network_enabled": settings.network_enabled}

    return app


app = create_app()
