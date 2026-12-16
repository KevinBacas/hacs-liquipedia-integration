"""The Liquipedia integration."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .coordinator import LiquipediaDataUpdateCoordinator
from .rosters import roster_unique_id

type LiquipediaConfigEntry = ConfigEntry[LiquipediaDataUpdateCoordinator]

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: LiquipediaConfigEntry) -> bool:
    """Set up Liquipedia from a config entry."""
    coordinator = LiquipediaDataUpdateCoordinator(hass, entry)

    if coordinator.team_mode:
        # Only a selection change retires a roster. A failed page stays registered.
        registry = er.async_get(hass)
        retained = {
            roster_unique_id(entry.entry_id, roster, suffix)
            for roster in coordinator.rosters
            for suffix in ("upcoming_match", "match_running")
        }
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (
                entity.unique_id.startswith(f"{entry.entry_id}_roster_")
                and entity.unique_id not in retained
            ):
                registry.async_remove(entity.entity_id)

    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: LiquipediaConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
