"""Domain exceptions raised by the service layer.

These carry no HTTP semantics on purpose. Routes are the only layer that
translates them into ``HTTPException`` responses (CLAUDE.md §5.1), which keeps
services usable from tests and future CLIs without a web framework.
"""

from __future__ import annotations


class Flickr8kError(Exception):
    """Base class for every error this application raises deliberately."""


class ImageNotFoundError(Flickr8kError):
    """No image with the requested id exists in the index."""

    def __init__(self, image_id: str) -> None:
        """Record the id that missed so the route can echo it back.

        Args:
            image_id: The identifier that was looked up.
        """
        super().__init__(f"No image with id {image_id!r}")
        self.image_id = image_id


class ProjectionUnavailableError(Flickr8kError):
    """The 2-D projection has not been computed for this data directory.

    Unlike :class:`DatasetUnavailableError` this is *not* a startup failure. The
    map view is an optional capability layered on an optional artefact, so the
    application serves everything else and reports this per request, letting the
    client hide the view rather than the whole app breaking.
    """


class DatasetUnavailableError(Flickr8kError):
    """The on-disk artefacts the API reads are missing or unreadable.

    Raised at startup rather than per request: the API is a pure reader of what
    ``scripts/ingest.py`` produces (CLAUDE.md §4.2), so a missing index is an
    operator error to surface immediately, not a condition to degrade through.
    """
