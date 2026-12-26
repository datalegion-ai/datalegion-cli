"""Company Enrichment, Search and Discover commands."""

from __future__ import annotations

import json
import sys
from typing import Annotated

import typer

from datalegion_cli.async_typer import async_command
from datalegion_cli.commands import (
    CursorOpt,
    EsQueryOpt,
    FieldsExclude,
    FieldsInclude,
    FiltersOpt,
    LimitOpt,
    MinConfidence,
    QueryArg,
    SqlOpt,
    TitleOpt,
    api_call,
    search_inputs,
)
from datalegion_cli.output import emit_json

app = typer.Typer(name="company", help="Company Enrichment, Search and Discover.")


RequiredFields = Annotated[
    str | None,
    typer.Option(
        "--required",
        help="Fields a match must have, with AND, OR and parentheses, e.g. 'domain AND socials'.",
    ),
]


@app.command()
@async_command
async def enrich(
    domain: Annotated[str | None, typer.Option("--domain", "-d", help="Company domain.")] = None,
    name: Annotated[str | None, typer.Option("--name", "-n", help="Company name.")] = None,
    legion_id: Annotated[str | None, typer.Option("--legion-id", help="Legion ID.")] = None,
    linkedin_id: Annotated[
        str | None, typer.Option("--linkedin-id", help="LinkedIn numeric ID.")
    ] = None,
    social_url: Annotated[
        str | None, typer.Option("--social-url", help="Social profile URL.")
    ] = None,
    ticker_symbol: Annotated[
        str | None, typer.Option("--ticker", "-t", help="Stock ticker symbol.")
    ] = None,
    industry: Annotated[
        str | None, typer.Option("--industry", help="Industry (narrows name matching).")
    ] = None,
    min_confidence: MinConfidence = None,
    titlecase: TitleOpt = False,
    required_fields: RequiredFields = None,
    include_fields: FieldsInclude = None,
    exclude_fields: FieldsExclude = None,
    stdin: Annotated[bool, typer.Option("--stdin", help="Read JSON payload from stdin.")] = False,
) -> None:
    """Enrich a company by domain, name, LinkedIn, or ticker symbol.

    Examples:
        datalegion-cli company enrich --domain example.datalegion.ai
        datalegion-cli company enrich --name "Acme Corp" --industry "Software"
        datalegion-cli company enrich --ticker AAPL --fields "name,industry,size"
        echo '{"domain":"example.datalegion.ai"}' | datalegion-cli company enrich --stdin
    """
    if stdin:
        payload = json.load(sys.stdin)
    else:
        payload = dict(
            domain=domain,
            name=name,
            legion_id=legion_id,
            linkedin_id=linkedin_id,
            social_url=social_url,
            ticker_symbol=ticker_symbol,
            industry=industry,
            min_confidence=min_confidence,
            titlecase=titlecase,
            required_fields=required_fields,
            include_fields=include_fields,
            exclude_fields=exclude_fields,
        )
    async with api_call(paid=True) as client:
        emit_json(await client.company_enrich(**payload))


@app.command()
@async_command
async def search(
    query: QueryArg = None,
    filters: FiltersOpt = None,
    sql: SqlOpt = None,
    es_query: EsQueryOpt = None,
    limit: LimitOpt = 1,
    cursor: CursorOpt = None,
    titlecase: TitleOpt = False,
    include_fields: FieldsInclude = None,
    exclude_fields: FieldsExclude = None,
) -> None:
    """Search for companies with --filters, SQL or a query object: exactly one.

    Examples:
        datalegion-cli company search --filters '{"industry": "software development", "locations.city": "austin"}' --limit 20
        datalegion-cli company search "SELECT * FROM companies WHERE industry ILIKE '%software%' AND size IN ('51-200', '201-500')"
        datalegion-cli company search --es-query '{"term": {"domain": "stripe.com"}}' --limit 100
        datalegion-cli company search --filters '{"industry": "software development", "locations.city": "austin"}' --limit 100 --cursor <next_cursor>
    """
    async with api_call(paid=True) as client:
        result = await client.company_search(
            **search_inputs(query, filters, sql, es_query),
            limit=limit,
            cursor=cursor,
            titlecase=titlecase,
            include_fields=include_fields,
            exclude_fields=exclude_fields,
        )
        emit_json(result)


@app.command()
@async_command
async def count(
    query: QueryArg = None,
    filters: FiltersOpt = None,
    sql: SqlOpt = None,
    es_query: EsQueryOpt = None,
) -> None:
    """Count the companies a search would match, rounded, without returning any. Free.

    Takes what search takes. total_status is about, at_least (counting ran out of time) or under (fewer than 10).
    Fields that identify one record (ids, names, emails, phones, URLs) are refused: use enrich for one record.

    Examples:
        datalegion-cli company count --filters '{"industry": "software development", "locations.city": "austin"}'
        datalegion-cli company count "SELECT * FROM companies WHERE industry ILIKE '%software%' AND size IN ('51-200', '201-500')"
    """
    # pylint: disable=duplicate-code  # Typer reads the options from each command's own signature
    async with api_call() as client:
        emit_json(await client.company_count(**search_inputs(query, filters, sql, es_query)))


@app.command()
@async_command
async def discover(
    query: Annotated[str, typer.Argument(help="Natural language company search query.")],
    limit: LimitOpt = 1,
    cursor: CursorOpt = None,
    titlecase: TitleOpt = False,
    include_fields: FieldsInclude = None,
    exclude_fields: FieldsExclude = None,
) -> None:
    """Search for companies using natural language (Beta).

    For the next page, pass the previous page's next_cursor as --cursor with the same query: it reruns the same search.

        datalegion-cli company discover "banks in Ohio" --limit 100 --cursor <next_cursor>
    """
    async with api_call(paid=True) as client:
        result = await client.company_discover(
            query=query,
            limit=limit,
            cursor=cursor,
            titlecase=titlecase,
            include_fields=include_fields,
            exclude_fields=exclude_fields,
        )
        emit_json(result)
