r"""Translation of domain filters into LanceDB predicate expressions.

Split out of :mod:`app.repositories.image_repository` so that module is about
*reaching* the table and this one is about *describing* what to keep. It is the
only place that knows the store speaks DataFusion SQL — the layers above work in
:class:`~app.models.domain.ImageFilter` terms and never see a quote.

The dialect notes below were each confirmed by executing them against the real
8 000-row table (CLAUDE.md §6), not recalled:

* ``array_to_string(captions, ' ')`` flattens the list column, which is what
  makes "any caption contains X" expressible at all.
* ``LOWER(...) LIKE '%x%'`` gives the case-insensitive substring match.
* ``ESCAPE '\\'`` is honoured, and is required: an unescaped ``%`` in the needle
  matches every row in the corpus, and an unescaped ``_`` matches any character.
* ``IN`` accepts a parenthesised list of quoted literals.
* ``false`` is accepted as a standalone predicate and matches nothing, which is
  what an empty id restriction has to compile to.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final

from app.models.domain import ImageFilter

#: Escape character introduced by :func:`escape_like_pattern` and declared to
#: the engine with ``ESCAPE``. Backslash is conventional, and SQL string
#: literals give it no meaning of their own, so it survives quoting unchanged.
LIKE_ESCAPE: Final = "\\"

#: Predicate for "keep nothing". Needed because ``IN ()`` is a syntax error, so
#: an empty id restriction cannot be expressed as a membership test.
MATCH_NOTHING: Final = "false"


def escape_sql_literal(value: str) -> str:
    """Escape a string for inclusion between single quotes.

    Callers already constrain these values at the request schema; this is
    defence in depth for the one place caller-supplied text reaches a query
    expression. SQL string literals escape a quote by doubling it.

    Args:
        value: Raw value to embed.

    Returns:
        The value with embedded single quotes doubled.
    """
    return value.replace("'", "''")


def escape_like_pattern(value: str) -> str:
    r"""Neutralise ``LIKE`` wildcards in a user-supplied substring.

    Without this, a caption filter of ``%`` matches the entire corpus and ``_``
    matches any single character — the user typed a literal, not a pattern.
    Verified against the real table: unescaped, ``%`` returns all 8 000 rows;
    escaped, it returns none.

    The escape character itself is doubled first, so a needle containing a
    backslash cannot smuggle in an escape sequence.

    Args:
        value: Raw substring to search for.

    Returns:
        The substring with ``\``, ``%`` and ``_`` escaped, for use in a pattern
        declared with ``ESCAPE '\'``.
    """
    escaped = value.replace(LIKE_ESCAPE, LIKE_ESCAPE * 2)
    for wildcard in ("%", "_"):
        escaped = escaped.replace(wildcard, LIKE_ESCAPE + wildcard)
    return escaped


def _quoted_list(values: Iterable[str]) -> str:
    """Render values as a comma-separated list of escaped SQL literals."""
    return ", ".join(f"'{escape_sql_literal(value)}'" for value in values)


def build_filter_expression(image_filter: ImageFilter | None) -> str | None:
    """Translate a domain filter into a predicate.

    Args:
        image_filter: The narrowing to apply, or ``None``.

    Returns:
        A predicate for ``where()`` / ``count_rows(filter=...)``, or ``None``
        when every row qualifies and the query should carry no filter at all.
    """
    if image_filter is None or image_filter.is_empty:
        return None

    clauses: list[str] = []

    if image_filter.splits:
        clauses.append(f"split IN ({_quoted_list(image_filter.splits)})")

    if image_filter.caption_contains:
        needle = escape_sql_literal(escape_like_pattern(image_filter.caption_contains.lower()))
        clauses.append(
            f"LOWER(array_to_string(captions, ' ')) LIKE '%{needle}%' ESCAPE '{LIKE_ESCAPE}'"
        )

    if image_filter.ids is not None:
        clauses.append(
            build_id_membership_expression(image_filter.ids) if image_filter.ids else MATCH_NOTHING
        )

    return " AND ".join(clauses)


def build_id_equality_expression(image_id: str) -> str:
    """Build the predicate that selects exactly one row by id."""
    return f"id = '{escape_sql_literal(image_id)}'"


def build_id_membership_expression(image_ids: Iterable[str]) -> str:
    """Build the predicate that selects a set of rows by id.

    One ``IN`` rather than a query per id: an export of a few hundred selected
    images would otherwise be a few hundred separate scans.

    Args:
        image_ids: Ids to match. Must be non-empty — an empty ``IN ()`` list is
            a syntax error, and callers know to skip the query entirely.

    Returns:
        The membership predicate.
    """
    return f"id IN ({_quoted_list(image_ids)})"
