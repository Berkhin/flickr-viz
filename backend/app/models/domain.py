"""Internal domain models — the vocabulary shared by repositories and services.

These are deliberately distinct from the API DTOs in :mod:`app.models.schemas`
(CLAUDE.md §4.1). They describe what is *stored*: a record knows its
``file_name`` on disk but nothing about the URL a browser would fetch it from.
Turning one into the other is a presentation concern and happens at the route
boundary.

Frozen slotted dataclasses rather than Pydantic models: nothing here crosses a
trust boundary, so validation would only cost cycles on the read path.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

#: File formats the export endpoint can produce. ``csv`` is the spreadsheet and
#: pandas format; ``jsonl`` is the lossless one, because it carries the caption
#: list as a list instead of flattening it into fixed columns.
ExportFormat = Literal["csv", "jsonl"]

#: Data-quality selections the offline analysis makes available. Each resolves
#: to a set of image ids, so they compose with the split and caption filters
#: through the same query path rather than needing one of their own.
QualityFlag = Literal["near-duplicate", "cross-split-duplicate", "weak-captions"]


@dataclass(frozen=True, slots=True)
class ImageAnalysis:
    """What the offline data-quality pass measured about one image.

    Attributes:
        nearest_neighbour_id: The most similar *other* image in the corpus.
        nearest_neighbour_similarity: Cosine to it. Near 1.0 means a duplicate
            or a re-shoot; the corpus median is around 0.83.
        caption_rank: Median position of this image when each of its own
            captions is used as a query against the whole corpus. 1 is perfect.
            ``None`` when the caption pass was skipped — distinct from a bad
            rank, and the reason this is optional rather than defaulted.
    """

    nearest_neighbour_id: str
    nearest_neighbour_similarity: float
    caption_rank: int | None = None


@dataclass(frozen=True, slots=True)
class DuplicatePair:
    """Two images the embedding space cannot tell apart.

    Attributes:
        a: One image's id.
        b: The other's.
        a_split: Split of ``a``.
        b_split: Split of ``b``.
        similarity: Cosine between them.
        cross_split: Whether the two sit in different splits. This is the
            finding worth acting on — a near-duplicate spanning train and test
            means an evaluation on that test image measures memorisation.
    """

    a: str
    b: str
    a_split: str
    b_split: str
    similarity: float
    cross_split: bool


@dataclass(frozen=True, slots=True)
class CaptionRetrieval:
    """How well the corpus's own captions retrieve their images.

    The standard text-to-image recall-at-k, computed over the dataset's
    annotations rather than a held-out benchmark: it says how self-consistent
    the corpus is under the same model the tool searches with.

    Attributes:
        recall_at_1: Fraction of captions whose image ranks first.
        recall_at_5: Fraction ranking in the top five.
        recall_at_10: Fraction ranking in the top ten.
        captions: How many captions the figures were computed over.
    """

    recall_at_1: float
    recall_at_5: float
    recall_at_10: float
    captions: int


@dataclass(frozen=True, slots=True)
class ImageFilter:
    """A narrowing of the corpus, shared by browsing, search and export.

    Carries *intent* only. Turning it into a store query expression is the
    repository's job (CLAUDE.md §4.1) — nothing above that layer should know
    the captions are matched with SQL ``LIKE``.

    Attributes:
        splits: Splits to keep. Empty means "every split", which is why this is
            a tuple rather than a set with a sentinel: the empty case is the
            default and reads naturally.
        caption_contains: Case-insensitive substring that at least one of the
            image's captions must contain. ``None`` disables the check.
            Deliberately lexical — it is the complement to semantic search, not
            a worse version of it: a researcher comparing what CLIP retrieves
            for "dog" against what annotators actually wrote "dog" about needs
            both, and needs them to be different mechanisms.
        quality_flag: A finding from the offline analysis to narrow to. Unlike
            the other two this is not a property of a row, so it cannot be
            expressed as a predicate on the table; it is resolved into ``ids``
            at the route boundary. Everything downstream then treats it as an
            ordinary id filter, which is what lets it compose with the other
            two, with pagination and with export for free.
        ids: Exact ids to keep. ``None`` means no id restriction; an **empty
            tuple means keep nothing**, which is the honest answer when a
            quality flag was requested and the analysis that would satisfy it
            has not been computed. Collapsing those two cases into one would
            turn an unsatisfiable filter into a silently ignored one.
    """

    splits: tuple[str, ...] = ()
    caption_contains: str | None = None
    quality_flag: QualityFlag | None = None
    ids: tuple[str, ...] | None = None

    @property
    def is_empty(self) -> bool:
        """True when this filter would keep every row.

        Lets callers skip building an expression, and lets the service skip a
        second row count when the filtered total cannot differ from the corpus
        total.
        """
        return (
            not self.splits
            and not self.caption_contains
            and self.quality_flag is None
            and self.ids is None
        )


@dataclass(frozen=True, slots=True)
class ImageSummary:
    """Minimal record for grid/list views.

    Attributes:
        id: Flickr photo id (the filename without its extension).
        file_name: Basename under the images directory.
        split: Source split — ``train``, ``validation`` or ``test``.
    """

    id: str
    file_name: str
    split: str


@dataclass(frozen=True, slots=True)
class ImageDetail:
    """A single image with its full set of reference captions.

    Attributes:
        id: Flickr photo id.
        file_name: Basename under the images directory.
        split: Source split.
        captions: The human reference captions, in dataset column order.
            Flickr8k supplies five; blank ones were dropped at ingestion, so
            treat the count as "usually five", not "always five".
    """

    id: str
    file_name: str
    split: str
    captions: list[str]


@dataclass(frozen=True, slots=True)
class InspectedImage:
    """A single image together with whatever has been measured about it.

    The two halves come from different places — the captions from the index,
    the measurements from an optional offline artefact — and pairing them here
    means the route asks one service one question instead of assembling the
    answer itself.

    Attributes:
        detail: The record and its captions.
        analysis: Quality measurements, or ``None`` when none were computed.
    """

    detail: ImageDetail
    analysis: ImageAnalysis | None = None


@dataclass(frozen=True, slots=True)
class SearchHit:
    """One ranked result of a vector query.

    Attributes:
        image: The matched record, captions included.
        score: Cosine similarity in ``[-1, 1]``, higher is better. Derived from
            LanceDB's ``_distance`` at the repository boundary so nothing above
            it has to know the store reports a distance rather than a score.
    """

    image: ImageDetail
    score: float


@dataclass(frozen=True, slots=True)
class ExportRecord:
    """One row of an exported manifest.

    Distinct from :class:`SearchHit` because ``score`` is genuinely optional
    here: exporting a filtered slice of the corpus produces records that were
    never ranked against anything, and a sentinel score would invite a reader to
    compare it with a real one.

    Attributes:
        image: The record being exported, captions included.
        score: Cosine similarity, when the export came from a ranked query.
        position: The image's ``(x, y)`` on the embedding map, when one has been
            computed. Included so a selection lassoed off the map can be
            replotted outside the tool without re-deriving the projection.
        analysis: Quality measurements, when computed. Carried so a manifest can
            be filtered offline — dropping everything with a near-duplicate
            becomes one pandas expression instead of a second pass through the
            UI.
    """

    image: ImageDetail
    score: float | None = None
    position: tuple[float, float] | None = None
    analysis: ImageAnalysis | None = None


@dataclass(frozen=True, slots=True)
class ProjectionPoint:
    """One image's position on the 2-D embedding map.

    Attributes:
        id: Flickr photo id, the key back to the full record.
        split: Source split, so the map can be coloured by it.
        x: Horizontal coordinate, normalised into roughly ``[-1, 1]``.
        y: Vertical coordinate, on the same scale as ``x`` — the projection
            applies one scale factor to both axes, so the aspect ratio carries
            meaning and the client must not stretch them independently.
        matches: Whether this image satisfies the active filter. Non-matching
            points are still returned: seeing *where in the corpus* a filtered
            subset sits is the question a map answers and a grid cannot.
    """

    id: str
    split: str
    x: float
    y: float
    matches: bool


@dataclass(frozen=True, slots=True)
class Projection:
    """The whole embedding map, plus what is needed to read it honestly.

    Attributes:
        method: ``pca`` or ``tsne``.
        explained_variance_ratio: Per-component share of total variance, for
            PCA only. ``None`` for t-SNE, where the quantity does not exist —
            which is itself worth surfacing rather than defaulting to zero.
        points: Every image in the index.
        match_count: How many points satisfy the active filter.
    """

    method: str
    explained_variance_ratio: tuple[float, ...] | None
    points: list[ProjectionPoint]
    match_count: int


@dataclass(frozen=True, slots=True)
class DatasetStats:
    """Corpus-level counts for the researcher dashboard.

    Attributes:
        total_images: Rows in the index.
        images_by_split: Row count per split. Only splits actually present are
            listed — a ``--limit``ed ingestion run may contain just ``train``.
        near_duplicate_images: Images appearing in at least one near-duplicate
            pair, or ``None`` when no analysis has been computed.
        cross_split_duplicate_pairs: Near-duplicate pairs spanning two splits —
            the leakage count. ``None`` when no analysis has been computed.
        caption_retrieval: Corpus recall of its own captions, or ``None`` when
            the analysis was run with ``--no-captions``.
    """

    total_images: int
    images_by_split: dict[str, int]
    near_duplicate_images: int | None = None
    cross_split_duplicate_pairs: int | None = None
    caption_retrieval: CaptionRetrieval | None = None


@dataclass(frozen=True, slots=True)
class ImagePage:
    """One page of summaries plus the totals a paginator needs.

    Attributes:
        items: Summaries for the requested window.
        total: Rows matching the active filter, not the size of this page. This
            is what paginates.
        corpus_total: Rows in the whole index, ignoring the filter. Equal to
            ``total`` when no filter is active. Kept alongside rather than
            derived so the UI can say "2 014 of 8 000" without a second call.
        offset: Echo of the requested offset.
        limit: Echo of the requested limit.
    """

    items: list[ImageSummary]
    total: int
    corpus_total: int
    offset: int
    limit: int
