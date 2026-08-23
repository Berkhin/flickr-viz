"""Application startup and shutdown — where expensive resources are owned.

The CLIP model and the LanceDB table are process-wide singletons created
exactly once here and hung off ``app.state`` (CLAUDE.md §4.1). Loading the
bi-encoder costs seconds of CPU on this machine; doing it per request would be
indefensible, and doing it at import time would make the module unimportable
without a populated ``data/`` directory.

This module is the application's composition root: it is the one place allowed
to know about every layer at once, so that the layers need not know about each
other.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Final

import torch
from fastapi import FastAPI
from sentence_transformers import SentenceTransformer

from app.core.config import Settings, get_settings
from app.exceptions import DatasetUnavailableError
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.collection_repository import CollectionRepository
from app.repositories.image_repository import ImageRepository
from app.repositories.projection_repository import ProjectionRepository

LOGGER: Final = logging.getLogger(__name__)

#: Attribute on ``app.state`` holding :class:`AppResources`.
RESOURCES_ATTRIBUTE: Final = "resources"


@dataclass(frozen=True, slots=True)
class AppResources:
    """Long-lived objects shared by every request.

    Bundled into one typed container rather than scattered across ``app.state``
    attributes: ``state`` is untyped by nature, so a single well-known
    attribute holding a frozen dataclass gives the dependency layer something
    mypy can actually check.

    Attributes:
        settings: The resolved configuration this process started with.
        clip_model: The CLIP bi-encoder, used only for encoding text queries.
        image_repository: Open handle to the ingested index.
        projection_repository: The 2-D map, or ``None`` when the optional
            projection step has not been run. Typed optional rather than
            defaulted to an empty projection so that "not computed" and
            "computed and empty" stay distinguishable.
        analysis_repository: Data-quality measurements, or ``None`` on the same
            terms.
        collection_repository: The user's partition overlay. **Not** optional,
            unlike the two above: it is a store this process owns and creates on
            first open rather than an artefact an offline script may or may not
            have produced.
    """

    settings: Settings
    clip_model: SentenceTransformer
    image_repository: ImageRepository
    projection_repository: ProjectionRepository | None
    analysis_repository: AnalysisRepository | None
    collection_repository: CollectionRepository


def _verify_data_layout(settings: Settings) -> None:
    """Fail fast when the offline pipeline has not been run.

    The API is a pure reader of what ``scripts/ingest.py`` produces
    (CLAUDE.md §4.2). A missing corpus is an operator error, and a process that
    refuses to start with a clear message beats one that serves empty pages.

    Args:
        settings: Resolved configuration.

    Raises:
        DatasetUnavailableError: If the images directory is missing.
    """
    if not settings.images_dir.is_dir():
        raise DatasetUnavailableError(
            f"Images directory {settings.images_dir} does not exist. "
            "Run `python scripts/ingest.py` first."
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create resources before the first request and release them after the last.

    The loads below are synchronous and deliberately not offloaded to a worker
    thread: no request is served until this function reaches its ``yield``, so
    there is no event loop to keep responsive yet, and blocking here is what
    makes a startup failure observable as a failed startup.

    Args:
        app: The application whose ``state`` will hold the resources.

    Yields:
        Control to the server for the lifetime of the process.
    """
    settings = get_settings()
    _verify_data_layout(settings)

    if settings.torch_num_threads is not None:
        torch.set_num_threads(settings.torch_num_threads)

    LOGGER.info(
        "Loading CLIP model %r on %s (torch %s, %d thread(s))",
        settings.clip_model_id,
        settings.torch_device,
        torch.__version__,
        torch.get_num_threads(),
    )
    clip_model = SentenceTransformer(settings.clip_model_id, device=settings.torch_device)

    repository = ImageRepository.open(settings.lancedb_dir, settings.lancedb_table_name)
    projection = ProjectionRepository.load(settings.projection_path)
    analysis = AnalysisRepository.load(settings.analysis_path)

    # Seeded from the splits actually in the index, so a --limit'ed ingestion
    # never offers a collection that can only ever be empty.
    collections = CollectionRepository.open(
        settings.collections_path, repository.count_by_split().keys()
    )

    # setattr rather than `app.state.resources = ...` so the attribute name
    # lives in one constant shared with the dependency that reads it back.
    setattr(
        app.state,
        RESOURCES_ATTRIBUTE,
        AppResources(
            settings=settings,
            clip_model=clip_model,
            image_repository=repository,
            projection_repository=projection,
            analysis_repository=analysis,
            collection_repository=collections,
        ),
    )
    LOGGER.info("Startup complete — serving images from %s", settings.images_dir)

    try:
        yield
    finally:
        repository.close()
        LOGGER.info("Shutdown complete")
