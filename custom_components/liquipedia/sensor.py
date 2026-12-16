"""Support for Liquipedia sensors."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import LiquipediaConfigEntry
from .entity import LiquipediaMatchEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: LiquipediaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Liquipedia sensor platform."""
    # The integration already performed the coordinator's first refresh.
    # Updating again here can wait for the API rate limit and exceed the
    # entity platform's startup timeout.
    coordinator = config_entry.runtime_data
    entities = [LiquipediaUpcomingMatchSensor(coordinator, config_entry)]
    entities.extend(
        LiquipediaUpcomingMatchSensor(coordinator, config_entry, roster)
        for roster in coordinator.rosters
    )
    async_add_entities(entities)


class LiquipediaUpcomingMatchSensor(LiquipediaMatchEntity, SensorEntity):
    """Sensor showing the next upcoming match."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _suffix = "upcoming_match"
    _match_name = "Upcoming Match"

    @property
    def native_value(self) -> datetime | None:
        """Return the state of the sensor."""
        match = self._upcoming_match
        if match is None:
            return None
        return match["date"]

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the state attributes."""
        snapshot = self.coordinator.snapshot_for(self._roster)
        match = self._upcoming_match
        attributes = self.coordinator.match_attributes(match, self._roster)
        if match is None:
            return attributes or None
        attributes.update(
            title=match["title"],
            team1=match["team1"],
            team2=match["team2"],
            tournament=match.get("tournament") or self.coordinator.tournament,
            best_of=match.get("best_of"),
            last_updated=snapshot.updated_at.isoformat(),
        )
        return attributes

    @property
    def _upcoming_match(self) -> dict[str, Any] | None:
        """Return the next match that has not started."""
        snapshot = self.coordinator.snapshot_for(self._roster)
        if snapshot is None:
            return None
        now = dt_util.utcnow()
        return next(
            (
                match
                for match in snapshot.matches
                if match["date"] >= now
                and match.get("status") not in {"live", "finished"}
            ),
            None,
        )
