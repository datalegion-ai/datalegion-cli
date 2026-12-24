"""CLI command modules."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Annotated, Any

import typer

from datalegion_cli.client import APIError, LegionClient, exit_code
from datalegion_cli.output import emit_credits, emit_error, emit_search_warning

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

CursorOpt = Annotated[
    str | None,
    typer.Option(
        "--cursor",
        help="The previous page's next_cursor, with the same query, for the next page.",
    ),
]
TitleOpt = Annotated[bool, typer.Option("--titlecase", help="Title-case text fields in response.")]
LimitOpt = Annotated[int, typer.Option("--limit", "-l", help="Max results to return.")]
FieldsInclude = Annotated[
    str | None, typer.Option("--fields", help="Comma-separated fields to include.")
]
FieldsExclude = Annotated[
    str | None, typer.Option("--exclude", help="Comma-separated fields to exclude.")
]
MinConfidence = Annotated[
    str | None,
    typer.Option("--min-confidence", help="Minimum confidence: high, moderate, low."),
]
QueryArg = Annotated[
    str | None,
    typer.Argument(
        help="SQL, or a query object as JSON (the same as --sql or --es-query). Optional with --filters."
    ),
]
FiltersOpt = Annotated[
    str | None,
    typer.Option(
        "--filters",
        help=(
            "Filters as JSON, on the record's own field names: a value or a list (any of them), "
            '{"gte": .., "lte": ..}, {"exists": true}; {"and"|"or"|"not": ...} groups; keywords takes a Boolean string.'
        ),
    ),
]
SqlOpt = Annotated[
    str | None, typer.Option("--sql", help="A SELECT statement (no LIMIT: use --limit).")
]
EsQueryOpt = Annotated[
    str | None,
    typer.Option("--es-query", help="A query object in the Elasticsearch query syntax, as JSON."),
]


def _json_object(text: str, what: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as e:
        raise typer.BadParameter(f"{what} looks like JSON but doesn't parse: {e.msg}.") from e
    if not isinstance(value, dict):
        raise typer.BadParameter(f"{what} must be a JSON object.")
    return value


def search_inputs(
    query: str | None, filters: str | None, sql: str | None, es_query: str | None
) -> dict[str, Any]:
    """Exactly one search input, by its own name; a positional query is SQL or a query object."""
    given = [
        name
        for name, v in (
            ("query", query),
            ("--filters", filters),
            ("--sql", sql),
            ("--es-query", es_query),
        )
        if v
    ]
    if len(given) != 1:
        raise typer.BadParameter("Give exactly one of a query, --filters, --sql or --es-query.")
    if filters:
        return {"filters": _json_object(filters, "--filters")}
    if es_query:
        return {"es_query": _json_object(es_query, "--es-query")}
    if sql:
        return {"sql": sql}
    assert query is not None
    if query.lstrip().startswith("{"):
        return {"es_query": _json_object(query, "The query")}
    return {"sql": query}


@asynccontextmanager
async def api_call(*, paid: bool = False) -> AsyncGenerator[LegionClient]:
    """One command's client: prints an API error, shows what a paid call cost, always closes."""
    client = LegionClient()
    try:
        yield client
        if paid:
            emit_credits(client.last_credits_used, client.last_credits_remaining)
            emit_search_warning(client.last_search_warning)
    except APIError as e:
        emit_error(e.message, code=e.error, details=e.details, as_json=True)
        raise typer.Exit(exit_code(e)) from e
    finally:
        await client.close()
