"""Support for Liquipedia binary sensors."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import LiquipediaConfigEntry
from .entity import LiquipediaMatchEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: LiquipediaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Liquipedia binary sensor platform."""
    coordinator = config_entry.runtime_data
    entities = [LiquipediaMatchRunningBinarySensor(coordinator, config_entry)]
    entities.extend(
        LiquipediaMatchRunningBinarySensor(coordinator, config_entry, roster)
        for roster in coordinator.rosters
    )
    async_add_entities(entities)


class LiquipediaMatchRunningBinarySensor(LiquipediaMatchEntity, BinarySensorEntity):
    """Binary sensor reporting an explicitly live Liquipedia match."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _suffix = "match_running"
    _match_name = "Match Running"

    @property
    def _current_match(self) -> dict[str, Any] | None:
        """Return the match Liquipedia explicitly marks as live."""
        snapshot = self.coordinator.snapshot_for(self._roster)
        if snapshot is None:
            return None
        for match in reversed(snapshot.matches):
            if match.get("status") == "live":
                return match
        return None

    @property
    def is_on(self) -> bool | None:
        """Return whether a match is currently running."""
        if self._current_match is not None:
            return True
        snapshot = self.coordinator.snapshot_for(self._roster)
        if snapshot is None or (self._roster is None and snapshot.unavailable_games):
            return None
        return False

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the current match details."""
        match = self._current_match
        attributes = self.coordinator.match_attributes(match, self._roster)
        if match is None:
            return attributes or None
        attributes.update(
            title=match["title"],
            team1=match["team1"],
            team2=match["team2"],
            best_of=match.get("best_of"),
        )
        return attributes
