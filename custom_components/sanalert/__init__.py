"""SanAlert: the unofficial threat level from the air for one place in Poland (sanalert.pl).

Not an official warning system: it does not replace sirens, Alert RCB or instructions from the
authorities. The place stays in Home Assistant; only the public state and grid are fetched."""
from __future__ import annotations

import asyncio

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from . import core
from .const import CONF_CELL, CONF_VOIVODESHIP, DOMAIN
from .coordinator import SanAlertCoordinator

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]

type SanAlertConfigEntry = ConfigEntry[SanAlertCoordinator]


async def _backfill(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Share one bounded public read per HA start. A failed read leaves the place usable."""
    from .config_flow import fetch_grid

    def current():
        return entry.options if CONF_CELL in entry.options else entry.data

    saved = current()
    cell, owner = saved[CONF_CELL], saved.get(CONF_VOIVODESHIP, entry.data[CONF_VOIVODESHIP])
    if saved.get("other_voivodeships") is not None:
        return
    key = f"{DOMAIN}_startup_grid"
    if key not in hass.data:
        hass.data[key] = hass.async_create_task(fetch_grid(hass))
    try:
        grid = await asyncio.shield(hass.data[key])
    except Exception:
        return
    if not isinstance(grid, dict) or not isinstance(grid.get("cells"), dict) or grid["cells"].get(cell) != owner:
        return
    others = core.extra_regions(grid.get("other_voivodeships"), cell, owner)
    latest = current()
    if others is None or latest.get(CONF_CELL) != cell or latest.get(CONF_VOIVODESHIP, entry.data[CONF_VOIVODESHIP]) != owner:
        return
    if latest.get("other_voivodeships") is None:
        field = "options" if CONF_CELL in entry.options else "data"
        hass.config_entries.async_update_entry(entry, **{field: {**latest, "other_voivodeships": others}})


async def async_setup_entry(hass: HomeAssistant, entry: SanAlertConfigEntry) -> bool:
    await _backfill(hass, entry)
    coordinator = SanAlertCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # A new point or language (the options): the entities start again from it.
    entry.async_on_unload(entry.add_update_listener(_async_options_changed))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SanAlertConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Entry 1.1 → 1.2: SanAlert 1.0.0 made the place's grid cell the entry's unique id, so a second
    place in the same ~11 km square could not be added, and a place moved in the options would keep
    its old cell as its id. A place is its entry now; its entities and its device always were
    (`entry_id`), so nothing else changes and an older version still loads the entry."""
    if entry.version == 1 and entry.minor_version < 2:
        hass.config_entries.async_update_entry(entry, unique_id=None, minor_version=2)
    return True


async def _async_options_changed(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
