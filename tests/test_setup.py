"""Exercise the Liquipedia entry lifecycle through Home Assistant."""

from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from homeassistant import config_entries, loader
from homeassistant.const import STATE_OFF, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry, entity_registry

from custom_components.liquipedia.const import DOMAIN

UPCOMING_MATCH = "sensor.valorant_upcoming_match"
MATCH_RUNNING = "binary_sensor.valorant_match_running"


@pytest_asyncio.fixture
async def hass(tmp_path):
    """Provide a local Home Assistant instance with an empty config directory."""
    hass = HomeAssistant(str(tmp_path))
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await hass.config_entries.async_initialize()
    await device_registry.async_load(hass)
    await entity_registry.async_load(hass)
    try:
        with (
            patch("custom_components.liquipedia.config_flow.async_get_clientsession"),
            patch("custom_components.liquipedia.coordinator.async_get_clientsession"),
        ):
            yield hass
    finally:
        await hass.async_stop(force=True)


@pytest.fixture
def legacy_entry():
    """Represent an existing tournament entry from before tracking modes."""
    return config_entries.ConfigEntry(
        data={
            "game": "valorant",
            "name": "My tournament",
            "tournament": "cup/Match_Schedule",
        },
        discovery_keys=MappingProxyType({}),
        domain=DOMAIN,
        minor_version=1,
        options=None,
        source=config_entries.SOURCE_USER,
        subentries_data=None,
        title="My tournament",
        unique_id="valorant_cup/Match_Schedule",
        version=1,
    )


@pytest.mark.asyncio
async def test_legacy_setup_and_options_reload_poll_once_per_load(hass, legacy_entry):
    """Reload filters through options while preserving both legacy entity IDs."""
    date = datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)
    match = {"date": date, "title": "One vs Two", "team1": "One", "team2": "Two"}
    get_matches = AsyncMock(return_value=[match])
    with patch("custom_components.liquipedia.coordinator.LiquipediaAPI") as api:
        api.return_value.get_matches = get_matches
        await hass.config_entries.async_add(legacy_entry)
        await hass.async_block_till_done()

        assert legacy_entry.state is config_entries.ConfigEntryState.LOADED
        get_matches.assert_awaited_once_with("cup/Match_Schedule")
        assert hass.states.get(UPCOMING_MATCH).state == date.isoformat()
        assert hass.states.get(MATCH_RUNNING).state == STATE_OFF

        flow = await hass.config_entries.options.async_init(legacy_entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            flow["flow_id"], {"team_filter": "Other"}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()

    assert legacy_entry.state is config_entries.ConfigEntryState.LOADED
    assert legacy_entry.title == "My tournament"
    assert legacy_entry.unique_id == "valorant_cup/Match_Schedule"
    assert get_matches.await_count == 2
    assert hass.states.get(UPCOMING_MATCH).state == STATE_UNKNOWN
    assert hass.states.get(MATCH_RUNNING).state == STATE_OFF

    assert await hass.config_entries.async_unload(legacy_entry.entry_id)
    assert legacy_entry.state is config_entries.ConfigEntryState.NOT_LOADED
    assert not hasattr(legacy_entry, "runtime_data")


@pytest.mark.asyncio
async def test_setup_retries_source_error_and_recovers_with_empty_schedule(hass, legacy_entry):
    """A fetch failure and an empty schedule produce different Home Assistant states."""
    get_matches = AsyncMock(side_effect=[TimeoutError(), [], TimeoutError(), []])
    with patch("custom_components.liquipedia.coordinator.LiquipediaAPI") as api:
        api.return_value.get_matches = get_matches
        await hass.config_entries.async_add(legacy_entry)

    assert legacy_entry.state is config_entries.ConfigEntryState.SETUP_RETRY
    assert hass.states.get(MATCH_RUNNING) is None
    assert not hasattr(legacy_entry, "runtime_data")

    with patch("custom_components.liquipedia.coordinator.LiquipediaAPI") as api:
        api.return_value.get_matches = get_matches
        assert await hass.config_entries.async_reload(legacy_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(UPCOMING_MATCH).state == STATE_UNKNOWN
    assert hass.states.get(MATCH_RUNNING).state == STATE_OFF

    await legacy_entry.runtime_data.async_refresh()
    assert hass.states.get(UPCOMING_MATCH).state == STATE_UNAVAILABLE
    assert hass.states.get(MATCH_RUNNING).state == STATE_UNAVAILABLE
    await legacy_entry.runtime_data.async_refresh()
    assert hass.states.get(UPCOMING_MATCH).state == STATE_UNKNOWN
    assert hass.states.get(MATCH_RUNNING).state == STATE_OFF
    assert await hass.config_entries.async_unload(legacy_entry.entry_id)


@pytest.mark.asyncio
async def test_manual_schedule_alias_aborts_against_legacy_entry(hass, legacy_entry):
    """The canonical title cannot create a second copy of a stored legacy entry."""
    with patch("custom_components.liquipedia.coordinator.LiquipediaAPI") as api:
        api.return_value.get_matches = AsyncMock(return_value=[])
        await hass.config_entries.async_add(legacy_entry)
    await hass.async_block_till_done()

    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    flow_id = flow["flow_id"]
    await hass.config_entries.flow.async_configure(flow_id, {"mode": "tournament"})
    with patch("custom_components.liquipedia.config_flow.LiquipediaAPI") as api:
        api.return_value.get_tournaments = AsyncMock(return_value={})
        api.return_value.get_schedule_page = AsyncMock(return_value="Cup/Match Schedule")
        await hass.config_entries.flow.async_configure(flow_id, {"game": "valorant"})
        await hass.config_entries.flow.async_configure(flow_id, {"tournament": "manual-entry"})
        result = await hass.config_entries.flow.async_configure(flow_id, {"tournament": "Alias"})

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert hass.config_entries.async_entries(DOMAIN) == [legacy_entry]
    assert await hass.config_entries.async_unload(legacy_entry.entry_id)


def _team_entry(pages, *, new=False):
    """Build the persisted data of a new or pre-v1.4 team entry."""
    data = {"mode": "team", "team_name": "Gentle Mates", "team_pages": pages}
    if new:
        data["disable_globals"] = True
    return config_entries.ConfigEntry(
        data=data,
        discovery_keys=MappingProxyType({}),
        domain=DOMAIN,
        minor_version=1,
        options=None,
        source=config_entries.SOURCE_USER,
        subentries_data=None,
        title="Gentle Mates",
        unique_id="team_gentle mates",
        version=1,
    )


@pytest.mark.asyncio
async def test_team_upgrade_preserves_registry_and_removes_only_deselected_pages(hass):
    """Reconfigure an existing team, keeping custom IDs and one device."""
    entry = _team_entry({"valorant": "Gentle Mates", "rocketleague": "Gentle Mates"})
    registry = entity_registry.async_get(hass)
    legacy = registry.async_get_or_create(
        "sensor", DOMAIN, f"{entry.entry_id}_upcoming_match",
        suggested_object_id="my_old_match",
    )

    def entities():
        return {
            entity.unique_id: entity.entity_id
            for entity in entity_registry.async_entries_for_config_entry(registry, entry.entry_id)
        }

    with (
        patch("custom_components.liquipedia.coordinator.LiquipediaAPI") as api,
        patch("custom_components.liquipedia.config_flow.LiquipediaAPI") as lookup,
    ):
        api.return_value.get_team_matches = AsyncMock(return_value=[])
        lookup.return_value.search_teams = AsyncMock(return_value=["Gentle Mates", "Gentle Mates GC"])
        await hass.config_entries.async_add(entry)
        await hass.async_block_till_done()
        original = entities()
        assert len(original) == 6
        assert original[legacy.unique_id] == "sensor.my_old_match"
        assert hass.states.get(legacy.entity_id).state == STATE_UNKNOWN
        assert hass.states.get(legacy.entity_id).name == "Liquipedia Gentle Mates Upcoming Match"
        assert api.return_value.get_team_matches.await_count == 2

        for selected in (["Gentle Mates GC", "Gentle Mates"], ["Gentle Mates"]):
            flow = await hass.config_entries.options.async_init(entry.entry_id)
            configure = hass.config_entries.options.async_configure
            await configure(flow["flow_id"], {"games": ["valorant", "rocketleague"]})
            await configure(flow["flow_id"], {"team_match": selected})
            result = await configure(flow["flow_id"], {"team_match": ["Gentle Mates"]})
            assert result["type"] is FlowResultType.CREATE_ENTRY
            await hass.async_block_till_done()
            current = entities()
            assert original.items() <= current.items()
            assert len(current) == 4 + 2 * len(selected)
            assert len({registry.async_get(e).device_id for e in current.values()}) == 1
        assert api.return_value.get_team_matches.await_count == 7

        # A source outage during reload must not keep a deselected game registered.
        api.return_value.get_team_matches.side_effect = TimeoutError
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        await configure(flow["flow_id"], {"games": ["valorant"]})
        await configure(flow["flow_id"], {"team_match": ["Gentle Mates"]})
        await hass.async_block_till_done()
        assert entry.state is config_entries.ConfigEntryState.SETUP_RETRY
        assert len(entities()) == 4
        assert entities().items() <= original.items()
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_new_team_exposes_independent_rosters_and_optional_globals(hass):
    """A failed GC page leaves the main roster and Rocket League usable."""
    entry = _team_entry(
        {"valorant": ["Gentle Mates", "Gentle Mates GC"], "rocketleague": ["Gentle Mates"]},
        new=True,
    )
    date = datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)

    async def matches(page):
        if page == "Gentle Mates GC":
            raise TimeoutError
        return [{"date": date, "title": "Mates vs Two", "team1": page, "team2": "Two"}]

    with patch("custom_components.liquipedia.coordinator.LiquipediaAPI") as api:
        fetch = api.return_value.get_team_matches = AsyncMock(side_effect=matches)
        await hass.config_entries.async_add(entry)
        await hass.async_block_till_done()
        assert fetch.await_count == 3
        registry = entity_registry.async_get(hass)
        registered = entity_registry.async_entries_for_config_entry(registry, entry.entry_id)
        assert len(registered) == 8
        assert {e.original_name for e in registered if e.disabled_by} == {
            "Upcoming Match", "Match Running"
        }
        active = {e.original_name: hass.states.get(e.entity_id) for e in registered if not e.disabled_by}
        assert len(active) == 6
        assert active["Valorant Upcoming Match"].state == date.isoformat()
        assert active["Rocket League Match Running"].state == STATE_OFF
        assert active["Valorant GC Upcoming Match"].state == STATE_UNAVAILABLE
        assert active["Valorant GC Match Running"].state == STATE_UNAVAILABLE
        fetch.side_effect = None
        fetch.return_value = []
        await entry.runtime_data.async_refresh()
        assert hass.states.get(active["Valorant GC Match Running"].entity_id).state == STATE_OFF
    assert await hass.config_entries.async_unload(entry.entry_id)
