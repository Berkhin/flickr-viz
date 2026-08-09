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

from typing import Any

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from tests.conftest import CLIMB_ID, DOG_ID, MISSING_ID, SLIDE_ID, FakeClipModel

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
    }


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
# GET /api/dataset/{image_id}
# --------------------------------------------------------------------------- #


def test_get_image_returns_every_reference_caption(client: TestClient) -> None:
    """Detail serves the full caption set with a matching count."""
    response = client.get(f"/api/dataset/{DOG_ID}")

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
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
    body = response.json()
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
