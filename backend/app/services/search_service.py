"""Semantic search: encode a text query, then rank images against it.

This is the one place the API runs CLIP inference. CLAUDE.md §2 permits it as
the single exception to "embedding is an offline batch job": encoding a short
string is a ~tens-of-milliseconds forward pass over a handful of tokens,
nothing like the ~15 minutes an 8k-image pass costs on this CPU.

Framework-agnostic (CLAUDE.md §4.1) — no FastAPI import anywhere below.
"""

from __future__ import annotations

import logging
from functools import partial
from typing import Final, cast

import anyio.to_thread
import numpy as np
from numpy.typing import NDArray
from sentence_transformers import SentenceTransformer

from app.models.domain import SearchHit
from app.repositories.image_repository import ImageRepository

LOGGER: Final = logging.getLogger(__name__)


class SearchService:
    """Text→image retrieval over the pre-built CLIP index."""

    def __init__(
        self,
        repository: ImageRepository,
        model: SentenceTransformer,
        device: str,
    ) -> None:
        """Bind the service to its index and encoder.

        Args:
            repository: Source of vectors to rank.
            model: The CLIP bi-encoder, loaded once at application startup.
            device: Torch device for the forward pass; always ``"cpu"`` here.
        """
        self._repository = repository
        self._model = model
        self._device = device

    async def search(self, query: str, limit: int) -> list[SearchHit]:
        """Rank images by similarity to a natural-language query.

        Args:
            query: Free-text description; already trimmed and length-checked by
                the request schema.
            limit: Maximum hits to return.

        Returns:
            Hits ordered by decreasing cosine similarity, possibly empty if the
            index itself is empty.
        """
        vector = await anyio.to_thread.run_sync(self._encode_query, query)
        hits = await anyio.to_thread.run_sync(
            partial(self._repository.search_by_vector, vector, limit)
        )
        LOGGER.debug("Query %r returned %d hit(s)", query, len(hits))
        return hits

    def _encode_query(self, query: str) -> NDArray[np.float32]:
        """Project a text query into CLIP's shared image/text space.

        ``normalize_embeddings=True`` is **not** the sentence-transformers
        default (verified against the installed 5.7.0 signature) and is
        load-bearing twice over: it is what the ingestion script applied to the
        image side, and cosine ranking is only meaningful when both sides are
        unit length. Dropping it here would not raise — it would quietly skew
        every ranking.

        ``encode`` is used rather than 5.x's ``encode_query`` deliberately: the
        latter applies a retrieval prompt template that CLIP has no notion of,
        and the images were embedded with plain ``encode``. Both sides of a
        shared space must be produced the same way.

        Args:
            query: The text to embed.

        Returns:
            A ``(512,)`` float32 unit vector.
        """
        embedding = self._model.encode(
            query,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
            device=self._device,
        )
        # `encode`'s return type is a union driven by runtime flags;
        # `convert_to_numpy=True` with a single string pins it to a 1-D ndarray.
        array = cast(NDArray[np.float32], embedding)
        return array.astype(np.float32, copy=False)
