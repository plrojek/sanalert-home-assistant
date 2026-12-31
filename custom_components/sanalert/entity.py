"""What every SanAlert entity shares: the place's device, and the summary worked out from the state."""
from __future__ import annotations

from typing import Any

from homeassistant.const import CONF_NAME
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import core
from .const import CONF_CELL, CONF_LANGUAGE, CONF_VOIVODESHIP, DOMAIN
from .coordinator import SanAlertCoordinator


class SanAlertEntity(CoordinatorEntity[SanAlertCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: SanAlertCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        conf = {**entry.data, **entry.options}          # the options: a new point or language
        self._cell = conf[CONF_CELL]
        self._voivodeship = conf[CONF_VOIVODESHIP]
        self._language = conf[CONF_LANGUAGE]
        self._others = (entry.options if CONF_CELL in entry.options else entry.data).get("other_voivodeships")
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.data[CONF_NAME], manufacturer="Applied AI",
            model="SanAlert", entry_type=DeviceEntryType.SERVICE, configuration_url="https://sanalert.pl")

    @property
    def available(self) -> bool:
        # Blind is not calm: with no document, or an old one, the level reads "no_data" rather than
        # the entity going unavailable, so an automation can act on it. The official sensor has no
        # such state and goes unavailable instead (binary_sensor.py).
        return True

    def _summary(self) -> dict[str, Any]:
        # The rules see `current`: no document once it has been held for more than 60 s, whatever this
        # machine's clock says (freshness.py). The notice and the sources stay those of the data held.
        held, now = self.coordinator.data, dt_util.utcnow()
        try:
            s = core.summary(self.coordinator.current, self._cell, self._voivodeship, now, self._language, self._others)
            s.update(notice=core.notice(held, self._language), attribution=core.attribution(held, self._language))
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            # Valid JSON of the wrong shape: no data, as in the local MCP server. An entity that raises keeps
            # its last level, however old.
            s = core.summary(None, self._cell, self._voivodeship, now, self._language, self._others)
        return s

    @property
    def attribution(self) -> str:
        return self._summary()["attribution"]
