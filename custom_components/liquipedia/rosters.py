"""Stable identity and display names for tracked Liquipedia pages."""

from collections.abc import Mapping, Sequence

from .const import TEAM_GAMES
from .team_parser import normalize_title

type RosterKey = tuple[str, str]


def normalize_pages(pages: Mapping[str, str | Sequence[str]]) -> dict[str, list[str]]:
    """Read both v1.3 single titles and v1.4 page lists without mutating storage."""
    normalized = {}
    for game, titles in pages.items():
        values = [titles] if isinstance(titles, str) else titles
        normalized[game] = list(dict.fromkeys(normalize_title(page) for page in values))
    return normalized


def roster_label(organization: str, roster: RosterKey) -> str:
    """Name an entity relative to its organization, retaining the roster suffix."""
    game, title = roster
    name = normalize_title(organization)
    if title.casefold() == name.casefold():
        return TEAM_GAMES[game]
    if title[:len(name)].casefold() == name.casefold() and title[len(name):].startswith((" ", "/")):
        title = title[len(name):].lstrip(" /")
    if title.casefold() == TEAM_GAMES[game].casefold():
        return TEAM_GAMES[game]
    return f"{TEAM_GAMES[game]} {title}"


def roster_unique_id(entry_id: str, roster: RosterKey, suffix: str) -> str:
    """Use the game and canonical title, independent of order and display name."""
    game, title = roster
    return f"{entry_id}_roster_{game}_{title}_{suffix}"
