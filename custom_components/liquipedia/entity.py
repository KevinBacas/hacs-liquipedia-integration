"""Common identity, device and availability for both match sensors."""

from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import LiquipediaConfigEntry
from .const import CONF_DISABLE_GLOBALS, DOMAIN
from .coordinator import LiquipediaDataUpdateCoordinator
from .rosters import RosterKey, roster_label, roster_unique_id


class LiquipediaMatchEntity(CoordinatorEntity[LiquipediaDataUpdateCoordinator]):
    """Share one organization device, with an optional scope for one team page."""

    _suffix: str
    _match_name: str

    def __init__(
        self,
        coordinator: LiquipediaDataUpdateCoordinator,
        config_entry: LiquipediaConfigEntry,
        roster: RosterKey | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._roster = roster
        entry_id = config_entry.entry_id
        self._attr_has_entity_name = coordinator.team_mode
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name=f"Liquipedia {coordinator.label}",
            manufacturer="Liquipedia",
            model=coordinator.label,
        )
        if roster is not None:
            self._attr_unique_id = roster_unique_id(entry_id, roster, self._suffix)
            self._attr_name = f"{roster_label(coordinator.label, roster)} {self._match_name}"
            return

        self._attr_unique_id = f"{entry_id}_{self._suffix}"
        if coordinator.team_mode:
            self._attr_name = self._match_name
            self._attr_entity_registry_enabled_default = not config_entry.data.get(
                CONF_DISABLE_GLOBALS, False
            )
        else:
            self._attr_name = f"{coordinator.label} {self._match_name}"

    @property
    def available(self) -> bool:
        """A missing page only makes that roster unavailable."""
        return super().available and self.coordinator.snapshot_for(self._roster) is not None
