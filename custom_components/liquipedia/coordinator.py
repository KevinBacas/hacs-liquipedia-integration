"""Fetch and combine Liquipedia schedules for a Home Assistant entry."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import LiquipediaAPI
from .const import (
    CONF_GAME,
    CONF_MODE,
    CONF_TEAM_FILTER,
    CONF_TEAM_NAME,
    CONF_TEAM_PAGES,
    CONF_TOURNAMENT,
    DEFAULT_UPDATE_INTERVAL,
    LIQUIPEDIA_BASE_URL,
    MODE_TEAM,
)
from .rosters import RosterKey, normalize_pages

_LOGGER = logging.getLogger(__name__)
_SOURCE_ERRORS = (aiohttp.ClientError, TimeoutError, ValueError)
_STATUS_PRIORITY = {"live": 1, "finished": 2}


def _team_key(title: str) -> str:
    """Compare wiki titles independently of case, underscores and spacing."""
    return " ".join(title.replace("_", " ").split()).casefold()


@dataclass(frozen=True)
class MatchSnapshot:
    """The most recent successful data and which sources failed to refresh."""

    matches: tuple[dict[str, Any], ...]
    updated_at: datetime
    unavailable_games: tuple[str, ...] = ()
    unavailable_pages: tuple[RosterKey, ...] = ()
    roster_matches: dict[RosterKey, tuple[dict[str, Any], ...]] = field(default_factory=dict)


def _merge_team_matches(matches: Iterable[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    """Sort matches and retain the strongest explicit state for duplicates."""
    merged = {}
    for match in matches:
        key = (
            match["game"],
            match.get("tournament_page") or match.get("tournament"),
            match["date"],
            frozenset((_team_key(match["team1"]), _team_key(match["team2"]))),
        )
        previous = merged.get(key)
        priority = _STATUS_PRIORITY.get(match.get("status"), 0)
        if previous is None or priority > _STATUS_PRIORITY.get(previous.get("status"), 0):
            merged[key] = match
    return tuple(sorted(merged.values(), key=lambda match: (match["date"], match["game"])))


class LiquipediaDataUpdateCoordinator(DataUpdateCoordinator[MatchSnapshot]):
    """Poll a tournament or the selected games of a team."""

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        config = {**config_entry.data, **config_entry.options}
        self.team_mode = config.get(CONF_MODE) == MODE_TEAM
        self.tournament = config.get(CONF_TOURNAMENT, "")
        self._team_filter = _team_key(config.get(CONF_TEAM_FILTER) or "")
        session = async_get_clientsession(hass)
        self.rosters: tuple[RosterKey, ...] = ()
        if self.team_mode:
            self._team_pages = normalize_pages(config[CONF_TEAM_PAGES])
            self.rosters = tuple(
                (game, page) for game, pages in self._team_pages.items() for page in pages
            )
            self.label = config[CONF_TEAM_NAME]
            self._clients = {
                game: LiquipediaAPI(game, session) for game in self._team_pages
            }
        else:
            game = config[CONF_GAME]
            self.label = game.title()
            self._clients = {game: LiquipediaAPI(game, session)}

        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"Liquipedia {self.label}",
            update_interval=timedelta(seconds=DEFAULT_UPDATE_INTERVAL),
        )

    async def _async_update_data(self) -> MatchSnapshot:
        if self.team_mode:
            return await self._async_update_team()

        client = next(iter(self._clients.values()))
        try:
            matches = await client.get_matches(self.tournament)
        except _SOURCE_ERRORS as exception:
            raise UpdateFailed(str(exception)) from exception
        if self._team_filter:
            matches = [
                match for match in matches
                if self._team_filter in (_team_key(match["team1"]), _team_key(match["team2"]))
            ]
        return MatchSnapshot(tuple(matches), dt_util.utcnow())

    async def _async_update_team(self) -> MatchSnapshot:
        if not self.rosters:
            raise UpdateFailed("No Liquipedia team pages configured")
        results = await asyncio.gather(
            *(self._async_update_team_game(game, pages) for game, pages in self._team_pages.items()),
            return_exceptions=True,
        )
        roster_matches = {}
        for result in results:
            if isinstance(result, BaseException):
                raise result
            roster_matches.update(result)
        unavailable_pages = tuple(roster for roster in self.rosters if roster not in roster_matches)
        unavailable_games = tuple(dict.fromkeys(game for game, _ in unavailable_pages))
        if not roster_matches:
            sources = ", ".join(f"{game}/{page}" for game, page in unavailable_pages)
            raise UpdateFailed(f"Could not refresh Liquipedia for {sources}")
        return MatchSnapshot(
            _merge_team_matches(match for matches in roster_matches.values() for match in matches),
            dt_util.utcnow(),
            unavailable_games=unavailable_games,
            unavailable_pages=unavailable_pages,
            roster_matches=roster_matches,
        )

    async def _async_update_team_game(
        self, game: str, pages: list[str]
    ) -> dict[RosterKey, tuple[dict[str, Any], ...]]:
        # Queue at most one parse per wiki for this refresh. Large roster lists
        # can then make progress within the API's bounded host-wide parse wait.
        client = self._clients[game]
        roster_matches = {}
        for page in pages:
            try:
                matches = await client.get_team_matches(page)
            except _SOURCE_ERRORS as exception:
                _LOGGER.debug("Could not refresh Liquipedia for %s/%s: %s", game, page, exception)
                continue
            roster_matches[game, page] = _merge_team_matches(
                {**match, "game": game, "team_page": page} for match in matches
            )
        return roster_matches

    def snapshot_for(self, roster: RosterKey | None) -> MatchSnapshot | None:
        """Return the global snapshot or the successful snapshot for one roster."""
        if roster is None:
            return self.data
        if self.data is None or not self.last_update_success:
            return None
        matches = self.data.roster_matches.get(roster)
        if matches is None:
            return None
        return MatchSnapshot(matches, self.data.updated_at)

    def match_attributes(
        self, match: dict[str, Any] | None, roster: RosterKey | None = None
    ) -> dict[str, Any]:
        """Show Liquipedia attribution and coverage for the requested scope."""
        attributes: dict[str, Any] = {}
        if self.team_mode and roster is None and self.data is not None:
            attributes.update(
                data_complete=not self.data.unavailable_games,
                unavailable_games=list(self.data.unavailable_games),
                tracked_pages=[{"game": game, "page": page} for game, page in self.rosters],
                unavailable_pages=[
                    {"game": game, "page": page} for game, page in self.data.unavailable_pages
                ],
            )
        if self.team_mode:
            if match is not None:
                roster = match["game"], match["team_page"]
                attributes.update(tournament=match.get("tournament"), opponent=match.get("opponent"))
            if roster is None:
                return attributes
            game, page = roster
            attributes.update(game=game, team_page=page)
        elif match is not None:
            game = next(iter(self._clients))
            page = self.tournament
        else:
            return attributes
        slug = quote(page.replace(" ", "_"))
        attributes.update(attribution="Data provided by Liquipedia", source_url=f"{LIQUIPEDIA_BASE_URL}/{game}/{slug}")
        return attributes
