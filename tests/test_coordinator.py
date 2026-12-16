"""Verify both tracking modes and what the two entities report."""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.liquipedia.binary_sensor import (
    LiquipediaMatchRunningBinarySensor,
)
from custom_components.liquipedia.coordinator import LiquipediaDataUpdateCoordinator
from custom_components.liquipedia.sensor import LiquipediaUpcomingMatchSensor

LATER = datetime.now(timezone.utc) + timedelta(days=2)
SOONER = LATER - timedelta(days=1)
VALORANT = ("valorant", "Gentle Mates")
GAME_CHANGERS = ("valorant", "Gentle Mates GC")
ROCKET_LEAGUE = ("rocketleague", "Gentle Mates")
GENTLE_MATES = {
    "mode": "team",
    "team_name": "Gentle Mates",
    "team_pages": {"valorant": [VALORANT[1], GAME_CHANGERS[1]], "rocketleague": [ROCKET_LEAGUE[1]]},
}


def _match(date=SOONER, *, status="unknown", side1="Team Liquid", side2="Rival", opponent=None):
    return {
        "title": f"{side1} vs {side2}",
        "team1": side1,
        "team2": side2,
        "date": date,
        "status": status,
        "tournament": "Example Cup",
        "opponent": opponent or (side2 if side1 == "Team Liquid" else side1),
    }


def _client(*, matches=(), error=None):
    return MagicMock(
        get_matches=AsyncMock(return_value=list(matches), side_effect=error),
        get_team_matches=AsyncMock(return_value=list(matches), side_effect=error),
    )


def _make_coordinator(clients, *, data=None, options=None):
    hass = MagicMock()
    entry = MagicMock()
    entry.entry_id = "stable-id"
    entry.options = options or {}
    entry.data = data if data is not None else {
        "mode": "team",
        "team_name": "Team Liquid",
        "team_pages": {game: "Team Liquid" for game in clients},
    }
    with (
        patch("custom_components.liquipedia.coordinator.async_get_clientsession"),
        patch(
            "custom_components.liquipedia.coordinator.LiquipediaAPI",
            side_effect=lambda game, session: clients[game],
        ),
    ):
        coordinator = LiquipediaDataUpdateCoordinator(hass, entry)
    return coordinator, entry


@pytest.mark.asyncio
async def test_team_selects_next_game_and_explicit_live_across_all_games():
    league = _client(matches=[_match(LATER)])
    counterstrike = _client(matches=[
        _match(SOONER - timedelta(hours=1), status="finished"),
        _match(SOONER - timedelta(hours=2), status="live", side2="Current Opponent"),
        _match(SOONER, side1="Next Opponent", side2="Team Liquid"),
        _match(SOONER, side1="Team Liquid", side2="Next Opponent"),
    ])
    coordinator, entry = _make_coordinator({"leagueoflegends": league, "counterstrike": counterstrike})
    coordinator.data = await coordinator._async_update_data()
    upcoming = LiquipediaUpcomingMatchSensor(coordinator, entry)
    live = LiquipediaMatchRunningBinarySensor(coordinator, entry)

    league.get_team_matches.assert_awaited_once_with("Team Liquid")
    counterstrike.get_team_matches.assert_awaited_once_with("Team Liquid")
    assert len(coordinator.data.matches) == 4
    assert upcoming.native_value == SOONER
    assert upcoming.extra_state_attributes["game"] == "counterstrike"
    assert upcoming.extra_state_attributes["opponent"] == "Next Opponent"
    assert upcoming.extra_state_attributes["source_url"] == "https://liquipedia.net/counterstrike/Team_Liquid"
    assert live.is_on is True
    assert live.extra_state_attributes["opponent"] == "Current Opponent"


@pytest.mark.asyncio
@pytest.mark.parametrize("live_status, expected", [("unknown", None), ("live", True)])
async def test_partial_failure_keeps_healthy_data_but_prevents_a_false_off(live_status, expected):
    coordinator, entry = _make_coordinator({
        "leagueoflegends": _client(error=TimeoutError()),
        "counterstrike": _client(matches=[_match(status=live_status)]),
    })
    coordinator.data = await coordinator._async_update_data()
    live = LiquipediaMatchRunningBinarySensor(coordinator, entry)

    assert live.is_on is expected
    assert live.extra_state_attributes["data_complete"] is False
    assert live.extra_state_attributes["unavailable_games"] == ["leagueoflegends"]


@pytest.mark.asyncio
async def test_multiple_rosters_keep_their_own_matches_and_source_attribution():
    valorant = _client()
    valorant.get_team_matches.side_effect = [
        [_match(LATER, side1=VALORANT[1], side2="VCT Rival")],
        [_match(SOONER, side1=GAME_CHANGERS[1], side2="GC Rival", opponent="GC Rival")],
    ]
    rocket_league = _client(matches=[_match(LATER, side1=ROCKET_LEAGUE[1], side2="RLCS Rival")])
    coordinator, entry = _make_coordinator(
        {"valorant": valorant, "rocketleague": rocket_league}, data=GENTLE_MATES
    )

    assert coordinator.rosters == (VALORANT, GAME_CHANGERS, ROCKET_LEAGUE)
    assert coordinator.snapshot_for(GAME_CHANGERS) is None
    coordinator.data = await coordinator._async_update_data()

    assert valorant.get_team_matches.await_args_list == [call(VALORANT[1]), call(GAME_CHANGERS[1])]
    rocket_league.get_team_matches.assert_awaited_once_with(ROCKET_LEAGUE[1])
    assert coordinator.snapshot_for(None) is coordinator.data
    upcoming = LiquipediaUpcomingMatchSensor(coordinator, entry)
    assert upcoming.native_value == SOONER
    assert upcoming.extra_state_attributes["game"] == "valorant"
    assert upcoming.extra_state_attributes["team_page"] == GAME_CHANGERS[1]
    assert upcoming.extra_state_attributes["opponent"] == "GC Rival"
    assert upcoming.extra_state_attributes["source_url"] == "https://liquipedia.net/valorant/Gentle_Mates_GC"
    for roster in coordinator.rosters:
        snapshot = coordinator.snapshot_for(roster)
        assert snapshot.updated_at == coordinator.data.updated_at
        assert len(snapshot.matches) == 1
        assert (snapshot.matches[0]["game"], snapshot.matches[0]["team_page"]) == roster
        assert coordinator.match_attributes(None, roster)["team_page"] == roster[1]


@pytest.mark.asyncio
async def test_same_game_partial_failure_leaves_healthy_empty_rosters_available():
    valorant = _client()
    valorant.get_team_matches.side_effect = [TimeoutError(), []]
    coordinator, entry = _make_coordinator(
        {"valorant": valorant, "rocketleague": _client()}, data=GENTLE_MATES
    )
    coordinator.data = await coordinator._async_update_data()

    assert coordinator.snapshot_for(VALORANT) is None
    for roster in (GAME_CHANGERS, ROCKET_LEAGUE):
        snapshot = coordinator.snapshot_for(roster)
        assert snapshot.matches == ()
        assert snapshot.unavailable_games == ()
        assert snapshot.unavailable_pages == ()
    live = LiquipediaMatchRunningBinarySensor(coordinator, entry)
    assert live.is_on is None
    assert live.extra_state_attributes == {
        "data_complete": False,
        "tracked_pages": [{"game": game, "page": page} for game, page in coordinator.rosters],
        "unavailable_games": ["valorant"],
        "unavailable_pages": [{"game": VALORANT[0], "page": VALORANT[1]}],
    }


@pytest.mark.asyncio
async def test_global_deduplication_across_rosters_retains_each_rosters_data():
    valorant = _client()
    valorant.get_team_matches.side_effect = [
        [_match(status="live", side1=VALORANT[1], side2=GAME_CHANGERS[1])],
        [_match(status="finished", side1=GAME_CHANGERS[1], side2=VALORANT[1])],
    ]
    coordinator, entry = _make_coordinator(
        {"valorant": valorant, "rocketleague": _client()}, data=GENTLE_MATES
    )
    coordinator.data = await coordinator._async_update_data()

    assert len(coordinator.data.matches) == 1
    assert coordinator.data.matches[0]["status"] == "finished"
    assert coordinator.data.matches[0]["team_page"] == GAME_CHANGERS[1]
    assert coordinator.snapshot_for(VALORANT).matches[0]["status"] == "live"
    assert coordinator.snapshot_for(GAME_CHANGERS).matches[0]["status"] == "finished"
    assert LiquipediaMatchRunningBinarySensor(coordinator, entry).is_on is False


@pytest.mark.asyncio
async def test_large_roster_list_queues_one_parse_at_a_time_per_wiki():
    pages = [f"Gentle Mates/Roster {index}" for index in range(7)]
    in_flight = False

    async def get_team_matches(page):
        nonlocal in_flight
        assert not in_flight, f"Concurrent request for {page}"
        in_flight = True
        await asyncio.sleep(0)
        in_flight = False
        return []

    valorant = _client(error=get_team_matches)
    coordinator, _ = _make_coordinator(
        {"valorant": valorant}, data={**GENTLE_MATES, "team_pages": {"valorant": pages}}
    )
    coordinator.data = await coordinator._async_update_data()

    assert valorant.get_team_matches.await_args_list == [call(page) for page in pages]
    assert len(coordinator.data.roster_matches) == len(pages)
    assert coordinator.data.unavailable_pages == ()


@pytest.mark.asyncio
async def test_distinguishes_no_published_match_from_total_failure():
    league = _client()
    coordinator, entry = _make_coordinator({"leagueoflegends": league})
    roster = ("leagueoflegends", "Team Liquid")
    await coordinator.async_refresh()

    assert coordinator.snapshot_for(roster).matches == ()
    assert LiquipediaUpcomingMatchSensor(coordinator, entry).native_value is None
    assert LiquipediaMatchRunningBinarySensor(coordinator, entry).is_on is False

    league.get_team_matches.side_effect = ValueError("Changed layout")
    await coordinator.async_refresh()

    assert isinstance(coordinator.last_exception, UpdateFailed)
    assert "leagueoflegends/Team Liquid" in str(coordinator.last_exception)
    assert coordinator.snapshot_for(roster) is None


@pytest.mark.asyncio
async def test_finished_duplicate_overrides_live_match():
    client = _client(matches=[_match(status="finished"), _match(status="live")])
    coordinator, entry = _make_coordinator({"counterstrike": client})
    coordinator.data = await coordinator._async_update_data()

    assert len(coordinator.data.matches) == 1
    assert LiquipediaUpcomingMatchSensor(coordinator, entry).native_value is None
    assert LiquipediaMatchRunningBinarySensor(coordinator, entry).is_on is False


@pytest.mark.asyncio
@pytest.mark.parametrize("options, expected", [({}, True), ({"team_filter": " TEAM_LIQUID "}, False)])
async def test_existing_tournament_keeps_entities_and_optional_filter_applies_to_both(options, expected):
    client = _client(matches=[
        _match(SOONER, status="live", side1="Random Team"),
        _match(SOONER, status="finished"),
        _match(LATER, side1="Opponent", side2="Team Liquid"),
    ])
    coordinator, entry = _make_coordinator(
        {"valorant": client}, data={"game": "valorant", "tournament": "Cup"}, options=options
    )
    coordinator.data = await coordinator._async_update_data()
    upcoming = LiquipediaUpcomingMatchSensor(coordinator, entry)
    live = LiquipediaMatchRunningBinarySensor(coordinator, entry)

    client.get_matches.assert_awaited_once_with("Cup")
    client.get_team_matches.assert_not_awaited()
    assert upcoming.unique_id == "stable-id_upcoming_match"
    assert live.unique_id == "stable-id_match_running"
    assert coordinator.rosters == ()
    assert upcoming.native_value == LATER
    assert live.is_on is expected


@pytest.mark.asyncio
async def test_team_options_replace_the_configured_games():
    client = _client()
    coordinator, _ = _make_coordinator(
        {"counterstrike": client},
        data={"mode": "team", "team_name": "Liquid", "team_pages": {"leagueoflegends": "Team Liquid"}},
        options={"team_pages": {"counterstrike": "Team Liquid"}},
    )
    await coordinator._async_update_data()
    client.get_team_matches.assert_awaited_once_with("Team Liquid")


@pytest.mark.asyncio
async def test_simultaneous_live_rosters_keep_their_own_match_and_next_opponent():
    valorant = _client()
    feeds = [
        [
            _match(SOONER, status="live", side1=page, side2=f"Live {index}"),
            _match(LATER, side1=page, side2=f"Next {index}"),
        ]
        for index, (_, page) in enumerate((VALORANT, GAME_CHANGERS))
    ]
    valorant.get_team_matches.side_effect = feeds
    coordinator, entry = _make_coordinator(
        {"valorant": valorant, "rocketleague": _client()}, data=GENTLE_MATES
    )
    coordinator.data = await coordinator._async_update_data()

    for index, roster in enumerate((VALORANT, GAME_CHANGERS)):
        running = LiquipediaMatchRunningBinarySensor(coordinator, entry, roster)
        upcoming = LiquipediaUpcomingMatchSensor(coordinator, entry, roster)
        assert running.is_on is True
        assert running.extra_state_attributes["team2"] == f"Live {index}"
        assert upcoming.native_value == LATER
        assert upcoming.extra_state_attributes["team2"] == f"Next {index}"
    assert LiquipediaMatchRunningBinarySensor(coordinator, entry, ROCKET_LEAGUE).is_on is False
