"""The blueprint (blueprints/automation/sanalert_level.yaml), run by Home Assistant from its own blueprints
folder: when it runs the reader's actions is what SanAlert's notifications do (contract/push.v1.md)."""
import asyncio
import datetime as dt
import shutil
from pathlib import Path

import pytest
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.sanalert import core

BLUEPRINTS = Path(__file__).parents[1] / "blueprints"
SENSOR = "sensor.dom_poziom"
NOW = dt.datetime(2026, 12, 30, 2, 0, tzinfo=dt.timezone.utc)
STEP_S = 10


def attributes(level: str, tick: int) -> dict:
    """What the level sensor shows beside its state; `data_age_s` moves with every poll."""
    doc = {"v": 1, "generated_at": "2026-12-30T02:00:00Z", "levels_valid": level != "no_data", "health": {"status": "ok"},
           "cells": {"511:156": {"level": level, "drivers": []}} if level in core.LEVELS[1:] else {}, "official": []}
    s = core.summary(doc, "511:156", "lubelskie", NOW, "pl")
    assert s.pop("level") == level
    return {**s, "data_age_s": tick % 60}


@pytest.fixture
def night(hass, freezer, tmp_path):
    """`await night("near 5, quiet 11", from_level)`: each state with its minutes, after an hour of quiet.
    Returns the minute and the kind of everything the automation ran."""
    async def run(states: str, from_level: str, *after: dict, boot=None, legacy_sensor=False) -> list[str]:
        shutil.copytree(BLUEPRINTS, tmp_path / "blueprints")
        hass.config.config_dir = str(tmp_path)
        freezer.move_to(NOW - dt.timedelta(hours=1))
        initial = "no_data" if boot else "quiet"
        hass.states.async_set(SENSOR, initial, attributes(initial, 0))
        assert await async_setup_component(hass, "automation", {"automation": {"use_blueprint": {
            "path": "sanalert_level.yaml", "input": {
                "level_sensor": SENSOR, "from_level": from_level,
                "level_actions": [{"event": "ran", "event_data": {"what": "{{ states(level_sensor) }}"}}, *after],
                "no_data_actions": [{"event": "ran", "event_data": {"what": "no data"}}]}}}})
        await hass.async_block_till_done()
        assert [s.state for s in hass.states.async_all("automation")] == ["on"]      # the blueprint loaded
        ran = async_capture_events(hass, "ran")
        freezer.move_to(NOW)
        if boot:
            hass.bus.async_fire(boot)
        tick = 0
        quiet_since = None
        for level, minutes in (s.split() for s in states.split(", ")):
            for _ in range(int(float(minutes) * 60 / STEP_S)):
                reading = "quiet" if level == "silent" else level
                quiet_since = (quiet_since or (NOW + dt.timedelta(seconds=tick * STEP_S)).timestamp()) if level == "quiet" else None
                if level == "unavailable":
                    hass.states.async_set(SENSOR, level)
                else:
                    attrs = attributes(reading, tick)
                    if not legacy_sensor:
                        attrs["quiet_since"] = quiet_since
                    hass.states.async_set(SENSOR, reading, attrs)
                async_fire_time_changed(hass)
                for _ in range(20):         # async_block_till_done would wait for the run, and the run is the cool-down
                    await asyncio.sleep(0)
                tick += 1
                freezer.tick(STEP_S)
        await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
        return [f"{(e.time_fired - NOW).total_seconds() / 60:g} {e.data['what']}" for e in ran]
    return run


@pytest.mark.parametrize("from_level, states, ran", [
    # The same level once in 20 minutes, however it wavers, and then again.
    ("near", "near 3, approaching 2, near 3, approaching 14, near 5", ["0 near", "22 near"]),
    # A higher one at once; falling back is no news, in the cool-down or after it.
    ("approaching", "approaching 4, near 2, approaching 30", ["0 approaching", "4 near"]),
    ("approaching", "near 25, approaching 5", ["0 near"]),
    # Ten quiet minutes end the episode, nine do not.
    ("near", "near 1, quiet 11, near 5", ["0 near", "12 near"]),
    ("near", "near 1, quiet 9, near 5", ["0 near"]),
    # Below the chosen level nothing runs.
    ("near", "activity 5, approaching 30", []),
    ("near", "near 1, quiet 10, near 5", ["0 near", "11 near"]),
    # An outage has its own actions and does not reset or extend the cool-down.
    ("near", "near 5, no_data 4, near 3", ["0 near", "7 no data"]),
    ("approaching", "near 5, no_data 3, approaching 3", ["0 near", "7 no data"]),
    ("approaching", "approaching 5, no_data 3, near 3", ["0 approaching", "7 no data", "8 near"]),
    ("near", "near 19, no_data 1, near 3", ["0 near", "20 near"]),
    ("near", "near 5, no_data 16, near 3", ["0 near", "7 no data", "21 near"]),
    ("near", "near 3, no_data 17, near 1", ["0 near", "5 no data", "20 near"]),
    ("approaching", "near 1, silent 10, approaching 1", ["0 near"]),
    ("near", "near 1, quiet 5, silent 1, quiet 5, near 1", ["0 near"]),
    ("near", "no_data 4, unavailable 4, no_data 4", ["2 no data"]),
    ("near", "no_data 60", ["2 no data"]),
    ("near", "unavailable 5, quiet 5", ["2 no data"]),
    ("near", "no_data 1, quiet 5", []),
    ("near", "no_data 1, activity 3, near 1", ["4 near"]),
])
async def test_when_it_runs_the_actions(night, from_level, states, ran):
    assert await night(states, from_level) == ran


async def test_a_rise_while_the_actions_run_is_not_lost(night):
    assert await night("approaching 0.5, near 5", "approaching", {"delay": {"minutes": 1}}) == ["0 approaching", "1 near"]


@pytest.mark.parametrize("event", ["homeassistant_started", "automation_reloaded"])
async def test_blind_at_start_or_reload(night, event):
    assert await night("no_data 6", "near", boot=event) == ["2 no data"]


async def test_an_outage_starts_during_slow_actions(night):
    ran = await night("approaching 0.16667, no_data 2.16667, near 1", "approaching", {"delay": {"seconds": 30}})
    assert ran == ["0 approaching", "2.16667 no data", "2.33333 near"]


@pytest.mark.parametrize("legacy_sensor, level, ran", [
    (True, "quiet", ["0 near", "11 near"]),
    (True, "silent", ["0 near", "11 near"]),  # Old sensors cannot distinguish silence from quiet.
    (False, "silent", ["0 near"]),
])
async def test_quiet_reset_when_upgrading_the_blueprint(night, legacy_sensor, level, ran):
    assert await night(f"near 1, {level} 10, near 15", "near", legacy_sensor=legacy_sensor) == ran
