"""Parsing the pipe tables in this project's hand-maintained markdown.

Extracted from migrate_from_markdown so the closed-positions reader can use
it without dragging in SQLModel and the whole app package. Copying it
instead would have duplicated the malformed-row behaviour below, and a
duplicated parser diverges the first time only one copy is fixed.

Pure: text in, dicts out. No database, no filesystem.
"""

from __future__ import annotations

from datetime import date


_HEADER_ALIASES = {
    "账户": "Account",
    "Avg Cost": "AvgCost",
    "Target 1": "Target1",
    "Target 2": "Target2",
}


def _clean_header(raw: str) -> str:
    return _HEADER_ALIASES.get(raw, raw)


def _parse_money(raw: str) -> float:
    """Real files prefix costs/prices with '$' and sometimes '~' (approximate
    value) or commas for thousands, e.g. '~$65.00', '$1,302.62'.

    The sign comes BEFORE the currency symbol -- '-$132.00', '+$3' -- so it
    has to be lifted off first. Stripping in the other order leaves the sign
    glued to the digits behind a '$' and float() rejects the whole string.
    The import script never met this because every column it reads (cost,
    price) is unsigned; P&L carries both signs, and the real file writes the
    positive one explicitly.
    """
    cleaned = raw.strip().lstrip("~").replace(",", "")
    sign = 1.0
    if cleaned.startswith(("-", "−")):  # ASCII hyphen and Unicode minus
        sign = -1.0
        cleaned = cleaned[1:]
    elif cleaned.startswith("+"):
        cleaned = cleaned[1:]
    cleaned = cleaned.lstrip("$").strip()
    return sign * float(cleaned or 0)


def _parse_optional_money(raw: str | None) -> float | None:
    """Like _parse_money, but returns None for blank/placeholder cells
    (empty string, '—', '-') instead of coercing them to 0.0 — used for
    Stop/Target1/Target2, where 0.0 and "not set" are meaningfully
    different (a 0.0 stop would read as a real stop-loss at $0).
    """
    if raw is None:
        return None
    stripped = raw.strip()
    if stripped in ("", "—", "-"):
        return None
    return _parse_money(stripped)


def _parse_date(raw: str) -> date:
    return date.fromisoformat(raw.strip())


def _parse_tables(md_text: str) -> list[list[dict]]:
    """Split markdown text into one or more pipe-delimited tables and parse
    each independently. A file can contain several tables (positions.md has
    Active / Closed / ETF sections; transactions.md has a documentation
    table ahead of the real transaction log) — treating the whole file as a
    single table silently drops every table after the first.
    """
    lines = md_text.splitlines()
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line.strip().startswith("|"):
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)

    tables = []
    for block in blocks:
        if len(block) < 2:
            continue  # no data rows (e.g. an empty documentation table)
        headers = [_clean_header(h.strip()) for h in block[0].strip("|").split("|")]
        rows = []
        for line in block[2:]:  # skip header + separator row
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) != len(headers):
                # A malformed row (e.g. a literal ASCII '|' inside a Notes
                # cell, which is exactly why this project's real markdown
                # uses full-width '｜' instead) must never vanish silently —
                # print it so it shows up in the same summary output the
                # human is told to eyeball per spec §7.
                print(f"WARNING: skipping malformed row (cell/header count "
                      f"mismatch, expected {len(headers)} got {len(cells)}): {line!r}")
                continue
            rows.append(dict(zip(headers, cells)))
        tables.append(rows)
    return tables


def _find_table(tables: list[list[dict]], required_headers: set[str]) -> list[dict]:
    """Return the first parsed table whose rows contain all required_headers.
    Empty tables (0 data rows) can't be inspected for headers, so they're
    skipped in favor of the next candidate.
    """
    for rows in tables:
        if rows and required_headers <= set(rows[0].keys()):
            return rows
    return []


def _find_all_tables(tables: list[list[dict]], required_headers: set[str]) -> list[dict]:
    """Return rows from every parsed table whose header set is a superset of
    required_headers, concatenated. positions.md has THREE tables: Active
    Positions, Closed Positions, and ETF 赛道仓位 (ETF-basket tracks like
    GRID/SOXX/NVTS/COHR/IGV/ARKX). The Active and ETF tables both carry a
    "Status" column; the Closed table doesn't (it has "Closed Date" instead).
    Requiring "Status" in required_headers therefore merges Active + ETF
    (both are real current holdings) while excluding Closed rows, which
    would otherwise be silently mis-tagged as Active (they have no Status
    column, so a naive .get("Status", "Active") default would corrupt them).
    """
    merged: list[dict] = []
    for rows in tables:
        if rows and required_headers <= set(rows[0].keys()):
            merged.extend(rows)
    return merged
