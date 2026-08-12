"""Contract tests for the HTTP API.

Every test drives the real application through ``TestClient`` — real lifespan,
real dependency wiring, real services, real repository, real Pydantic
serialization — with only the LanceDB connection and the CLIP encoder replaced
by the doubles in ``conftest.py``. What is asserted here is therefore the
contract the frontend consumes, not the behaviour of a mock.

Ordering within a section runs happy path first, then boundaries, then
rejections.
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from tests.conftest import (
    CLIMB_ID,
    DOG_ID,
    MISSING_ID,
    PROJECTION_POSITIONS,
    PROJECTION_VARIANCE_RATIO,
    SLIDE_ID,
    FakeClipModel,
)

DOG_QUERY = "a dog running through shallow water"
CLIMB_QUERY = "a man climbing a rock face"


# --------------------------------------------------------------------------- #
# GET /api/dataset/stats
# --------------------------------------------------------------------------- #


def test_stats_reports_totals_and_per_split_breakdown(client: TestClient) -> None:
    """Stats expose the corpus total and only the splits actually present."""
    response = client.get("/api/dataset/stats")

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {
        "total_images": 3,
        "images_by_split": {"train": 2, "validation": 1},
        "projection_available": False,
        "analysis_available": False,
        "near_duplicate_images": None,
        "cross_split_duplicate_pairs": None,
        "caption_retrieval": None,
    }


def test_stats_announces_the_projection_when_one_was_computed(
    client_with_projection: TestClient,
) -> None:
    """The flag is what lets the client show the map tab without probing for it."""
    response = client_with_projection.get("/api/dataset/stats")

    assert response.json()["projection_available"] is True


# --------------------------------------------------------------------------- #
# GET /api/dataset
# --------------------------------------------------------------------------- #


def test_list_images_returns_the_corpus_with_root_relative_urls(client: TestClient) -> None:
    """The default page carries every row plus a URL the client can use verbatim."""
    response = client.get("/api/dataset")

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert [item["id"] for item in body["items"]] == [DOG_ID, SLIDE_ID, CLIMB_ID]
    assert body["items"][0]["image_url"] == f"/images/{DOG_ID}.jpg"
    assert body["total"] == 3
    assert body["has_more"] is False


def test_list_images_echoes_the_requested_window(client: TestClient) -> None:
    """A partial window reports ``has_more`` against the corpus total, not the page."""
    response = client.get("/api/dataset", params={"offset": 1, "limit": 1})

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert [item["id"] for item in body["items"]] == [SLIDE_ID]
    assert (body["offset"], body["limit"], body["total"]) == (1, 1, 3)
    assert body["has_more"] is True


def test_list_images_past_the_end_returns_an_empty_page(client: TestClient) -> None:
    """Paging beyond the corpus is an empty result, not an error."""
    response = client.get("/api/dataset", params={"offset": 99, "limit": 10})

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["items"] == []
    assert body["total"] == 3
    assert body["has_more"] is False


def test_list_images_accepts_the_maximum_page_size(client: TestClient) -> None:
    """``limit=200`` is the documented ceiling and must be inside the bound."""
    response = client.get("/api/dataset", params={"limit": 200})

    assert response.status_code == status.HTTP_200_OK


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({"limit": 0}, "limit below the minimum"),
        ({"limit": 201}, "limit above MAX_PAGE_SIZE"),
        ({"offset": -1}, "negative offset"),
        ({"limit": "many"}, "non-integer limit"),
    ],
)
def test_list_images_rejects_out_of_range_pagination(
    client: TestClient, params: dict[str, Any], reason: str
) -> None:
    """Pagination bounds are enforced at the edge, so no bad window reaches the store."""
    response = client.get("/api/dataset", params=params)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason


# --------------------------------------------------------------------------- #
# GET /api/dataset — filtering
# --------------------------------------------------------------------------- #


def test_list_images_filters_by_split(client: TestClient) -> None:
    """One ``split`` keeps only that split, and the total follows the filter."""
    response = client.get("/api/dataset", params={"split": "train"})

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert [item["id"] for item in body["items"]] == [DOG_ID, SLIDE_ID]
    assert body["total"] == 2


def test_list_images_accepts_a_repeated_split_parameter(client: TestClient) -> None:
    """``split`` is repeatable and unions the splits rather than overwriting."""
    response = client.get("/api/dataset", params=[("split", "train"), ("split", "validation")])

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["total"] == 3


def test_list_images_reports_the_corpus_total_beside_the_filtered_total(
    client: TestClient,
) -> None:
    """A filtered page still says how large the whole corpus is, for "2 of 3"."""
    response = client.get("/api/dataset", params={"split": "validation"})

    body = response.json()
    assert body["total"] == 1
    assert body["corpus_total"] == 3


def test_list_images_filters_by_caption_substring_ignoring_case(client: TestClient) -> None:
    """The caption filter is a case-insensitive substring over all captions."""
    response = client.get("/api/dataset", params={"caption_contains": "SLIDE"})

    assert response.status_code == status.HTTP_200_OK
    assert [item["id"] for item in response.json()["items"]] == [SLIDE_ID]


def test_list_images_combines_the_split_and_caption_filters(client: TestClient) -> None:
    """Both filters apply together, not one or the other."""
    response = client.get("/api/dataset", params={"split": "train", "caption_contains": "climb"})

    body = response.json()
    assert body["items"] == []
    assert body["total"] == 0
    assert body["corpus_total"] == 3


@pytest.mark.parametrize("needle", ["%", "_"])
def test_list_images_treats_like_wildcards_as_literal_text(client: TestClient, needle: str) -> None:
    """A wildcard the user typed is a character to find, not a pattern to match.

    Unescaped, ``%`` matches every row and ``_`` matches any single character —
    both verified against the real store. Nothing in the fixtures contains
    either character, so a correct implementation returns nothing.
    """
    response = client.get("/api/dataset", params={"caption_contains": needle})

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["total"] == 0


def test_list_images_paginates_within_the_filtered_set(client: TestClient) -> None:
    """``offset`` walks the matches, not the underlying corpus."""
    response = client.get("/api/dataset", params={"split": "train", "offset": 1, "limit": 1})

    body = response.json()
    assert [item["id"] for item in body["items"]] == [SLIDE_ID]
    assert body["total"] == 2
    assert body["has_more"] is False


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({"split": "TRAIN"}, "uppercase split name"),
        ({"split": "train'; drop"}, "split carrying quote and punctuation"),
        ({"caption_contains": "   "}, "caption needle blank after trimming"),
        ({"caption_contains": "x" * 101}, "caption needle above the length ceiling"),
    ],
)
def test_list_images_rejects_malformed_filters(
    client: TestClient, params: dict[str, Any], reason: str
) -> None:
    """Filter values are constrained at the edge, before they reach a query."""
    response = client.get("/api/dataset", params=params)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason


# --------------------------------------------------------------------------- #
# GET /api/dataset/{image_id}
# --------------------------------------------------------------------------- #


def test_get_image_returns_every_reference_caption(client: TestClient) -> None:
    """Detail serves the full caption set with a matching count."""
    response = client.get(f"/api/dataset/{DOG_ID}")

    assert response.status_code == status.HTTP_200_OK
    body = response.json()["image"]
    assert body["id"] == DOG_ID
    assert body["split"] == "train"
    assert body["image_url"] == f"/images/{DOG_ID}.jpg"
    assert len(body["captions"]) == 5
    assert body["caption_count"] == 5
    assert body["captions"][0].startswith("A black dog")


def test_get_image_reports_a_caption_count_below_five(client: TestClient) -> None:
    """``caption_count`` is derived, not assumed to be five (blanks drop at ingestion)."""
    response = client.get(f"/api/dataset/{SLIDE_ID}")

    assert response.status_code == status.HTTP_200_OK
    body = response.json()["image"]
    assert body["caption_count"] == 4
    assert len(body["captions"]) == 4


def test_get_image_returns_404_for_an_unknown_id(client: TestClient) -> None:
    """A well-formed id that is absent is a 404 naming the id, not a 500."""
    response = client.get(f"/api/dataset/{MISSING_ID}")

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert MISSING_ID in response.json()["detail"]


@pytest.mark.parametrize("image_id", ["bad!id", "id with spaces", "quote'id"])
def test_get_image_returns_422_for_a_malformed_id(client: TestClient, image_id: str) -> None:
    """Ids outside the safe charset are rejected before reaching a filter expression."""
    response = client.get(f"/api/dataset/{image_id}")

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


# --------------------------------------------------------------------------- #
# POST /api/search
# --------------------------------------------------------------------------- #


def test_search_ranks_the_semantically_closest_image_first(client: TestClient) -> None:
    """The dog query retrieves the dog image at similarity 1.0."""
    response = client.post("/api/search", json={"query": DOG_QUERY})

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["query"] == DOG_QUERY
    assert body["count"] == 3
    assert body["results"][0]["image"]["id"] == DOG_ID
    assert body["results"][0]["score"] == pytest.approx(1.0)


def test_search_ranking_follows_the_query(client: TestClient) -> None:
    """A different query promotes a different image — ranking is computed, not canned."""
    response = client.post("/api/search", json={"query": CLIMB_QUERY})

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["results"][0]["image"]["id"] == CLIMB_ID


def test_search_returns_hits_in_descending_similarity(client: TestClient) -> None:
    """Distance is inverted to a score, so results must descend rather than ascend."""
    response = client.post("/api/search", json={"query": DOG_QUERY})

    scores = [result["score"] for result in response.json()["results"]]
    assert scores == sorted(scores, reverse=True)


def test_search_results_carry_full_image_detail(client: TestClient) -> None:
    """A hit is renderable on its own: captions and URL arrive with the score."""
    response = client.post("/api/search", json={"query": DOG_QUERY, "limit": 1})

    top = response.json()["results"][0]["image"]
    assert top["image_url"] == f"/images/{DOG_ID}.jpg"
    assert len(top["captions"]) == 5


def test_search_honours_the_requested_limit(client: TestClient) -> None:
    """``limit`` truncates the ranking and is reflected in ``count``."""
    response = client.post("/api/search", json={"query": DOG_QUERY, "limit": 2})

    body = response.json()
    assert body["count"] == 2
    assert len(body["results"]) == 2


def test_search_restricts_the_ranking_to_the_requested_split(client: TestClient) -> None:
    """A split filter narrows the candidates that get ranked at all."""
    response = client.post("/api/search", json={"query": DOG_QUERY, "splits": ["validation"]})

    assert response.status_code == status.HTTP_200_OK
    assert [hit["image"]["id"] for hit in response.json()["results"]] == [CLIMB_ID]


def test_search_applies_the_filter_before_ranking_not_after(client: TestClient) -> None:
    """The filter selects the candidate set; it does not sieve the global top-k.

    This is the whole reason the repository passes ``prefilter=True``. The dog
    query's global best match is in ``train``, so with ``limit=1`` a post-filter
    would take that one hit, discard it for being outside ``validation``, and
    return nothing. Pre-filtering ranks within the split and returns its best.
    """
    response = client.post(
        "/api/search", json={"query": DOG_QUERY, "limit": 1, "splits": ["validation"]}
    )

    body = response.json()
    assert body["count"] == 1
    assert body["results"][0]["image"]["id"] == CLIMB_ID


def test_search_restricts_the_ranking_by_caption_substring(client: TestClient) -> None:
    """The lexical caption filter composes with semantic ranking."""
    response = client.post("/api/search", json={"query": DOG_QUERY, "caption_contains": "slide"})

    assert [hit["image"]["id"] for hit in response.json()["results"]] == [SLIDE_ID]


def test_search_with_a_filter_matching_nothing_returns_an_empty_ranking(
    client: TestClient,
) -> None:
    """An over-narrow filter yields no hits rather than falling back to all of them."""
    response = client.post("/api/search", json={"query": DOG_QUERY, "splits": ["test"]})

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {"query": DOG_QUERY, "count": 0, "results": []}


def test_search_trims_the_query_before_encoding(client: TestClient) -> None:
    """Surrounding whitespace is stripped once, at the schema, and never re-added."""
    response = client.post("/api/search", json={"query": f"  {DOG_QUERY}  "})

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["query"] == DOG_QUERY
    assert body["results"][0]["image"]["id"] == DOG_ID


def test_search_normalizes_embeddings_for_cosine_ranking(
    client: TestClient, fake_clip_model: FakeClipModel
) -> None:
    """Guards the one flag that silently corrupts ranking if it is ever dropped.

    ``normalize_embeddings=True`` is not the ``sentence-transformers`` default and
    is what makes the stored unit vectors and the query vector comparable by
    cosine. Losing it would not raise anywhere — it would just skew every result
    — so the contract is asserted explicitly rather than left to inspection.
    """
    client.post("/api/search", json={"query": DOG_QUERY})

    assert len(fake_clip_model.encode_calls) == 1
    call = fake_clip_model.encode_calls[0]
    assert call["sentences"] == DOG_QUERY
    assert call["normalize_embeddings"] is True
    assert call["convert_to_numpy"] is True
    assert call["device"] == "cpu"


def test_search_requires_a_query_field(client: TestClient) -> None:
    """A body without ``query`` is a validation error, not an empty search."""
    response = client.post("/api/search", json={})

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        ({"query": ""}, "empty query"),
        ({"query": "   "}, "whitespace-only query collapses to empty after trimming"),
        ({"query": "x" * 501}, "query above MAX_QUERY_LENGTH"),
        ({"query": DOG_QUERY, "limit": 0}, "limit below the minimum"),
        ({"query": DOG_QUERY, "limit": 101}, "limit above MAX_SEARCH_LIMIT"),
        ({"query": DOG_QUERY, "top_k": 5}, "unknown field rejected by extra='forbid'"),
    ],
)
def test_search_rejects_invalid_payloads(
    client: TestClient, payload: dict[str, Any], reason: str
) -> None:
    """Every documented bound on the search payload is enforced before inference runs."""
    response = client.post("/api/search", json=payload)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason


def test_rejected_search_never_runs_inference(
    client: TestClient, fake_clip_model: FakeClipModel
) -> None:
    """Validation short-circuits ahead of the encoder — a bad payload costs no CPU."""
    client.post("/api/search", json={"query": ""})

    assert fake_clip_model.encode_calls == []


# --------------------------------------------------------------------------- #
# POST /api/export
# --------------------------------------------------------------------------- #


def _csv_rows(body: str) -> list[dict[str, str]]:
    """Parse an exported CSV body into dict rows, header included."""
    return list(csv.DictReader(io.StringIO(body)))


def _jsonl_rows(body: str) -> list[dict[str, Any]]:
    """Parse an exported JSONL body into objects."""
    return [json.loads(line) for line in body.splitlines() if line]


def test_export_defaults_to_the_whole_corpus_as_csv(client: TestClient) -> None:
    """With no selection, the export is every row, in scan order."""
    response = client.post("/api/export", json={})

    assert response.status_code == status.HTTP_200_OK
    assert response.headers["content-type"].startswith("text/csv")
    rows = _csv_rows(response.text)
    assert [row["id"] for row in rows] == [DOG_ID, SLIDE_ID, CLIMB_ID]


def test_export_csv_spreads_captions_across_numbered_columns(client: TestClient) -> None:
    """Captions land in fixed columns, with the real count beside them."""
    response = client.post("/api/export", json={"ids": [DOG_ID]})

    row = _csv_rows(response.text)[0]
    assert row["caption_count"] == "5"
    assert row["caption_1"] == "A black dog runs through shallow water ."
    assert row["caption_5"] == "A black dog is playing in a creek ."


def test_export_csv_pads_the_caption_columns_of_a_short_record(client: TestClient) -> None:
    """A record with four captions still fills the fifth column, with nothing in it."""
    response = client.post("/api/export", json={"ids": [SLIDE_ID]})

    row = _csv_rows(response.text)[0]
    assert row["caption_count"] == "4"
    assert row["caption_5"] == ""


def test_export_leaves_the_score_column_empty_when_nothing_was_ranked(
    client: TestClient,
) -> None:
    """An unranked export must not invent a similarity for its rows."""
    response = client.post("/api/export", json={})

    assert {row["score"] for row in _csv_rows(response.text)} == {""}


def test_export_honours_the_filter(client: TestClient) -> None:
    """The same filter that narrows the grid narrows the manifest."""
    response = client.post("/api/export", json={"splits": ["validation"]})

    assert [row["id"] for row in _csv_rows(response.text)] == [CLIMB_ID]


def test_export_of_an_explicit_selection_keeps_the_requested_order(client: TestClient) -> None:
    """Ids come back in the order asked for, not the order the store scans."""
    response = client.post("/api/export", json={"ids": [CLIMB_ID, DOG_ID]})

    assert [row["id"] for row in _csv_rows(response.text)] == [CLIMB_ID, DOG_ID]


def test_export_of_a_selection_ignores_the_filter(client: TestClient) -> None:
    """An explicit selection wins: the user picked these exact images."""
    response = client.post("/api/export", json={"ids": [DOG_ID], "splits": ["validation"]})

    assert [row["id"] for row in _csv_rows(response.text)] == [DOG_ID]


def test_export_skips_ids_that_are_not_in_the_index(client: TestClient) -> None:
    """A stale id is dropped rather than failing the whole download."""
    response = client.post("/api/export", json={"ids": [MISSING_ID, DOG_ID]})

    assert response.status_code == status.HTTP_200_OK
    assert [row["id"] for row in _csv_rows(response.text)] == [DOG_ID]


def test_export_of_a_query_carries_similarity_scores(client: TestClient) -> None:
    """A ranked export is reproducible from the request and keeps its scores."""
    response = client.post("/api/export", json={"query": DOG_QUERY, "limit": 2})

    rows = _csv_rows(response.text)
    assert [row["id"] for row in rows] == [DOG_ID, SLIDE_ID]
    assert float(rows[0]["score"]) > float(rows[1]["score"])


def test_export_of_a_query_applies_the_filter_before_ranking(client: TestClient) -> None:
    """Ranked export inherits the search endpoint's pre-filter behaviour."""
    response = client.post(
        "/api/export", json={"query": DOG_QUERY, "limit": 1, "splits": ["validation"]}
    )

    assert [row["id"] for row in _csv_rows(response.text)] == [CLIMB_ID]


def test_export_jsonl_keeps_captions_as_a_list(client: TestClient) -> None:
    """JSONL is the lossless format: no fixed columns, no padding."""
    response = client.post("/api/export", json={"format": "jsonl", "ids": [SLIDE_ID]})

    assert response.headers["content-type"].startswith("application/x-ndjson")
    rows = _jsonl_rows(response.text)
    assert len(rows) == 1
    assert rows[0]["captions"] == [
        "Two children play on a red slide .",
        "Kids going down a playground slide .",
        "Children at a playground in the sun .",
        "A child slides down a red slide .",
    ]
    assert "score" not in rows[0]


def test_export_quotes_a_caption_containing_a_comma(client: TestClient) -> None:
    """CSV is written by the csv module, so punctuation cannot shift a column."""
    response = client.post("/api/export", json={"ids": [DOG_ID]})

    # Re-parsing is the assertion: a naive join would put the caption's own
    # separators into the wrong fields and the row would not round-trip.
    row = _csv_rows(response.text)[0]
    assert row["split"] == "train"
    assert row["file_name"] == f"{DOG_ID}.jpg"


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        ({"format": "parquet"}, "unsupported format"),
        ({"limit": 0}, "limit below the minimum"),
        ({"limit": 1001}, "limit above MAX_EXPORT_ROWS"),
        ({"ids": ["../etc/passwd"]}, "id outside the permitted charset"),
        ({"ids": ["a"] * 5001}, "selection above MAX_EXPORT_IDS"),
        ({"splits": ["TRAIN"]}, "malformed split"),
        ({"unknown": 1}, "unknown field rejected by extra='forbid'"),
    ],
)
def test_export_rejects_invalid_payloads(
    client: TestClient, payload: dict[str, Any], reason: str
) -> None:
    """Export bounds are enforced at the edge, like every other payload."""
    response = client.post("/api/export", json=payload)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason


# --------------------------------------------------------------------------- #
# GET /api/projection
# --------------------------------------------------------------------------- #


def test_projection_returns_404_when_none_has_been_computed(client: TestClient) -> None:
    """The map is optional, so its absence is a per-request 404, not a dead app."""
    response = client.get("/api/projection")

    assert response.status_code == status.HTTP_404_NOT_FOUND
    # The message has to name the fix: this is the one error an operator who ran
    # ingestion but not projection will actually hit.
    assert "scripts/project.py" in response.json()["detail"]


def test_projection_still_serves_the_rest_of_the_api(client: TestClient) -> None:
    """A missing projection must not degrade browsing or search."""
    assert client.get("/api/dataset").status_code == status.HTTP_200_OK
    assert client.post("/api/search", json={"query": DOG_QUERY}).status_code == status.HTTP_200_OK


def test_projection_returns_every_point_with_its_position(
    client_with_projection: TestClient,
) -> None:
    """Each image comes back with the coordinates the offline script assigned it."""
    response = client_with_projection.get("/api/projection")

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["method"] == "pca"
    assert body["count"] == 3
    positions = {point["id"]: [point["x"], point["y"]] for point in body["points"]}
    assert positions == PROJECTION_POSITIONS


def test_projection_reports_how_much_variance_the_axes_explain(
    client_with_projection: TestClient,
) -> None:
    """The honesty number: without it a reader over-reads the layout."""
    response = client_with_projection.get("/api/projection")

    assert response.json()["explained_variance_ratio"] == PROJECTION_VARIANCE_RATIO


def test_projection_carries_the_split_for_colouring(client_with_projection: TestClient) -> None:
    """Points know their split, which is what the map's legend is built from."""
    response = client_with_projection.get("/api/projection")

    splits = {point["id"]: point["split"] for point in response.json()["points"]}
    assert splits[CLIMB_ID] == "validation"


def test_projection_marks_filtered_out_points_instead_of_dropping_them(
    client_with_projection: TestClient,
) -> None:
    """Dimming beats hiding: where a subset sits is what a map is for."""
    response = client_with_projection.get("/api/projection", params={"split": "validation"})

    body = response.json()
    assert body["count"] == 3
    assert body["match_count"] == 1
    matches = {point["id"]: point["matches"] for point in body["points"]}
    assert matches == {DOG_ID: False, SLIDE_ID: False, CLIMB_ID: True}


def test_projection_marks_everything_as_matching_when_unfiltered(
    client_with_projection: TestClient,
) -> None:
    """With no filter every point matches, so nothing renders as dimmed."""
    response = client_with_projection.get("/api/projection")

    body = response.json()
    assert body["match_count"] == body["count"] == 3


@pytest.mark.parametrize(
    "projection_document",
    [
        {
            "method": "tsne",
            "count": 1,
            "points": {DOG_ID: [0.1, 0.2]},
        }
    ],
)
def test_projection_omits_images_the_artefact_does_not_cover(
    client_with_projection: TestClient,
) -> None:
    """A stale projection yields fewer points, not points at invented positions.

    Also covers t-SNE's missing variance ratio: the field is null rather than
    zero, because for t-SNE the quantity does not exist.
    """
    response = client_with_projection.get("/api/projection")

    body = response.json()
    assert body["method"] == "tsne"
    assert [point["id"] for point in body["points"]] == [DOG_ID]
    assert body["explained_variance_ratio"] is None


def test_export_carries_map_coordinates_when_a_projection_exists(
    client_with_projection: TestClient,
) -> None:
    """A selection lassoed off the map exports with the positions it was drawn from."""
    response = client_with_projection.post("/api/export", json={"ids": [CLIMB_ID]})

    row = _csv_rows(response.text)[0]
    assert (float(row["x"]), float(row["y"])) == tuple(PROJECTION_POSITIONS[CLIMB_ID])


def test_export_leaves_coordinates_empty_without_a_projection(client: TestClient) -> None:
    """The columns stay in the header so the format does not depend on optional state."""
    response = client.post("/api/export", json={"ids": [DOG_ID]})

    row = _csv_rows(response.text)[0]
    assert (row["x"], row["y"]) == ("", "")


# --------------------------------------------------------------------------- #
# Data-quality analysis
# --------------------------------------------------------------------------- #


def test_inspecting_an_image_without_an_analysis_reports_none(client: TestClient) -> None:
    """The analysis is optional, so its absence is a null field, not a failure."""
    response = client.get(f"/api/dataset/{DOG_ID}")

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["analysis"] is None


def test_inspecting_an_image_surfaces_its_nearest_neighbour(
    client_with_analysis: TestClient,
) -> None:
    """The inspector is where a duplicate becomes one click away from its twin."""
    response = client_with_analysis.get(f"/api/dataset/{DOG_ID}")

    analysis = response.json()["analysis"]
    assert analysis["nearest_neighbour_id"] == SLIDE_ID
    assert analysis["nearest_neighbour_similarity"] == pytest.approx(0.991)
    assert analysis["caption_rank"] == 1


def test_stats_report_the_leakage_count(client_with_analysis: TestClient) -> None:
    """The finding worth acting on gets a number on the dashboard."""
    body = client_with_analysis.get("/api/dataset/stats").json()

    assert body["analysis_available"] is True
    assert body["near_duplicate_images"] == 3
    assert body["cross_split_duplicate_pairs"] == 1
    assert body["caption_retrieval"]["recall_at_1"] == pytest.approx(0.29)
    assert body["caption_retrieval"]["captions"] == 14


@pytest.mark.parametrize(
    ("flag", "expected"),
    [
        ("near-duplicate", [DOG_ID, SLIDE_ID, CLIMB_ID]),
        ("cross-split-duplicate", [DOG_ID, CLIMB_ID]),
        ("weak-captions", [CLIMB_ID]),
    ],
)
def test_quality_flags_narrow_the_gallery(
    client_with_analysis: TestClient, flag: str, expected: list[str]
) -> None:
    """Each finding is reachable as an ordinary filtered listing."""
    response = client_with_analysis.get("/api/dataset", params={"quality_flag": flag})

    assert response.status_code == status.HTTP_200_OK
    assert [item["id"] for item in response.json()["items"]] == expected


def test_a_quality_flag_composes_with_the_split_filter(
    client_with_analysis: TestClient,
) -> None:
    """Resolving the flag to ids is what lets it intersect the other filters."""
    response = client_with_analysis.get(
        "/api/dataset", params={"quality_flag": "cross-split-duplicate", "split": "validation"}
    )

    assert [item["id"] for item in response.json()["items"]] == [CLIMB_ID]


def test_a_quality_flag_without_an_analysis_matches_nothing(client: TestClient) -> None:
    """An unsatisfiable filter returns nothing rather than being ignored.

    Silently dropping it would show the whole corpus under a heading that
    claims to be a list of near-duplicates, which is worse than empty.
    """
    response = client.get("/api/dataset", params={"quality_flag": "near-duplicate"})

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["items"] == []
    assert body["total"] == 0
    assert body["corpus_total"] == 3


def test_quality_flags_narrow_search_and_export(client_with_analysis: TestClient) -> None:
    """The flag reaches the ranking and the manifest, not just the grid."""
    search = client_with_analysis.post(
        "/api/search", json={"query": DOG_QUERY, "quality_flag": "weak-captions"}
    )
    assert [hit["image"]["id"] for hit in search.json()["results"]] == [CLIMB_ID]

    export = client_with_analysis.post("/api/export", json={"quality_flag": "weak-captions"})
    assert [row["id"] for row in _csv_rows(export.text)] == [CLIMB_ID]


def test_export_carries_the_quality_columns(client_with_analysis: TestClient) -> None:
    """A manifest that carries the measurements can be filtered offline."""
    row = _csv_rows(client_with_analysis.post("/api/export", json={"ids": [DOG_ID]}).text)[0]

    assert row["nn_id"] == SLIDE_ID
    assert float(row["nn_similarity"]) == pytest.approx(0.991)
    assert row["caption_rank"] == "1"


def test_export_leaves_the_quality_columns_empty_without_an_analysis(
    client: TestClient,
) -> None:
    """The header does not depend on optional state; only the cells do."""
    row = _csv_rows(client.post("/api/export", json={"ids": [DOG_ID]}).text)[0]

    assert (row["nn_id"], row["nn_similarity"], row["caption_rank"]) == ("", "", "")


def test_rejects_an_unknown_quality_flag(client: TestClient) -> None:
    """The flag is a closed set, validated at the edge."""
    response = client.get("/api/dataset", params={"quality_flag": "suspicious"})

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


# --------------------------------------------------------------------------- #
# POST /api/search — by example image
# --------------------------------------------------------------------------- #


def test_search_by_image_ranks_the_corpus_against_it(client: TestClient) -> None:
    """An image's own stored vector is the query; no inference is involved."""
    response = client.post("/api/search", json={"image_id": DOG_ID})

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["query"] == f"similar to {DOG_ID}"
    assert body["count"] == 2


def test_search_by_image_excludes_the_query_image(client: TestClient) -> None:
    """Returning the image itself would spend a result slot on a perfect tautology."""
    response = client.post("/api/search", json={"image_id": DOG_ID})

    assert DOG_ID not in [hit["image"]["id"] for hit in response.json()["results"]]


def test_search_by_image_still_fills_the_requested_limit(client: TestClient) -> None:
    """Dropping the query image must not silently shorten the result set."""
    response = client.post("/api/search", json={"image_id": DOG_ID, "limit": 2})

    assert response.json()["count"] == 2


def test_search_by_image_runs_no_inference(
    client: TestClient, fake_clip_model: FakeClipModel
) -> None:
    """The whole point: the vector already exists, so the encoder is never touched."""
    client.post("/api/search", json={"image_id": DOG_ID})

    assert fake_clip_model.encode_calls == []


def test_search_by_image_honours_the_filter(client: TestClient) -> None:
    """Search by example pre-filters exactly as search by text does."""
    response = client.post("/api/search", json={"image_id": DOG_ID, "splits": ["validation"]})

    assert [hit["image"]["id"] for hit in response.json()["results"]] == [CLIMB_ID]


def test_search_by_an_unknown_image_returns_404(client: TestClient) -> None:
    """A stale id is a missing resource, not an empty ranking."""
    response = client.post("/api/search", json={"image_id": MISSING_ID})

    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        ({}, "neither query nor image_id"),
        ({"query": DOG_QUERY, "image_id": DOG_ID}, "both targets at once"),
    ],
)
def test_search_requires_exactly_one_target(
    client: TestClient, payload: dict[str, Any], reason: str
) -> None:
    """Ambiguous and empty requests are both 422 rather than a service branch."""
    response = client.post("/api/search", json=payload)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason


def test_export_can_take_a_neighbour_ranking(client: TestClient) -> None:
    """Export mirrors search: a manifest of an image's neighbours, with scores."""
    response = client.post("/api/export", json={"image_id": DOG_ID, "limit": 2})

    rows = _csv_rows(response.text)
    assert DOG_ID not in [row["id"] for row in rows]
    assert all(row["score"] for row in rows)
