"""Read mirrored boards in one query, retaining the source tables as fallback."""
import logging
import os
import re


_SOURCE = re.compile(r"[a-z0-9_]{1,63}")
_LATEST = """
    SELECT source, captured_at AS insert_time, payload::text AS data
    FROM rank_store.current_board
    WHERE source = ANY($1::text[])
      AND captured_at BETWEEN EXTRACT(EPOCH FROM NOW())::bigint - 5400
                          AND EXTRACT(EPOCH FROM NOW())::bigint
"""


def is_board_source(source):
    return isinstance(source, str) and source != "myblog" and _SOURCE.fullmatch(source) is not None


async def fetch_boards(conn, cards):
    if os.getenv("HOTRANK_READ_CURRENT") != "1":
        return {}
    sources = list(dict.fromkeys(
        card["tablename"] for card in cards
        if isinstance(card, dict) and is_board_source(card.get("tablename"))
    ))
    if not sources:
        return {}
    try:
        rows = await conn.fetch(_LATEST, sources, timeout=3)
        return {row["source"]: row for row in rows}
    except Exception as exc:
        logging.warning("Current board lookup failed (%s), using source tables", type(exc).__name__)
        return {}


async def fetch_source_board(conn, source):
    if not is_board_source(source):
        raise ValueError("Invalid board source")
    return await conn.fetchrow(
        f'SELECT data, insert_time FROM public."{source}" '
        "WHERE insert_time IS NOT NULL ORDER BY insert_time DESC, id DESC LIMIT 1"
    )
