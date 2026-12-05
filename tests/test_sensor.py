"""Tests for the Plant Monitor Plus sensor platform."""

from unittest.mock import patch

import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    snapshot_platform,
)
from syrupy.assertion import SnapshotAssertion

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import (
    LAST_WATERED_ENTITY_ID,
    MOISTURE_ENTITY_ID,
    PROBLEM_ENTITY_ID,
    SOURCE_ENTITY_ID,
    setup_integration,
)

pytestmark = pytest.mark.usefixtures("moisture_sensor")


@pytest.mark.parametrize(
    "platform",
    [
        pytest.param(Platform.SENSOR, id="sensor"),
        pytest.param(Platform.BINARY_SENSOR, id="binary-sensor"),
        pytest.param(Platform.BUTTON, id="button"),
    ],
)
async def test_entities(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    platform: Platform,
) -> None:
    """Test entity state, names, units, icons, and device associations."""
    with patch("custom_components.plant_monitor_plus.PLATFORMS", [platform]):
        await setup_integration(hass, mock_config_entry)
    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


@pytest.mark.parametrize(
    ("entity_id", "expected_state"),
    [
        pytest.param(MOISTURE_ENTITY_ID, "20.0", id="moisture"),
        pytest.param(PROBLEM_ENTITY_ID, STATE_ON, id="problem"),
        pytest.param(LAST_WATERED_ENTITY_ID, STATE_UNKNOWN, id="last-watered"),
    ],
)
async def test_entity_id_changes(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    entity_id: str,
    expected_state: str,
) -> None:
    """Test repeated renames preserve subscriptions and support unloading."""
    await setup_integration(hass, mock_config_entry)
    runtime = mock_config_entry.runtime_data
    with patch.object(
        runtime, "register_moisture_callback", wraps=runtime.register_moisture_callback
    ) as register:
        for new_entity_id in (f"{entity_id}_first", f"{entity_id}_second"):
            entity_registry.async_update_entity(entity_id, new_entity_id=new_entity_id)
            await hass.async_block_till_done()
            assert hass.states.get(entity_id) is None
            entity_id = new_entity_id
    register.assert_not_called()

    hass.states.async_set(SOURCE_ENTITY_ID, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE

    hass.states.async_set(SOURCE_ENTITY_ID, "20")
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == expected_state

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    hass.states.async_set(SOURCE_ENTITY_ID, "50")
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE


@pytest.mark.parametrize(
    ("source_state", "expected"),
    [
        pytest.param("20.5", "20.5", id="numeric"),
        pytest.param("unknown", "unavailable", id="unknown"),
        pytest.param("unavailable", "unavailable", id="unavailable"),
        pytest.param("invalid", "unavailable", id="non-numeric"),
    ],
)
async def test_source_updates(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    source_state: str,
    expected: str,
) -> None:
    """Test source reports update the moisture value and timestamp availability."""
    await setup_integration(hass, mock_config_entry)
    hass.states.async_set(SOURCE_ENTITY_ID, source_state)
    await hass.async_block_till_done()
    assert hass.states.get(MOISTURE_ENTITY_ID).state == expected
    assert (
        hass.states.get(LAST_WATERED_ENTITY_ID).state
        == {"20.5": "unknown", "unavailable": "unavailable"}[expected]
    )


async def test_source_recovery(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test removing and restoring a source state restores sensor availability."""
    await setup_integration(hass, mock_config_entry)
    hass.states.async_remove(SOURCE_ENTITY_ID)
    await hass.async_block_till_done()
    assert hass.states.get(MOISTURE_ENTITY_ID).state == "unavailable"
    hass.states.async_set(SOURCE_ENTITY_ID, "40")
    await hass.async_block_till_done()
    assert hass.states.get(MOISTURE_ENTITY_ID).state == "40.0"
    assert hass.states.get(LAST_WATERED_ENTITY_ID).state == "unknown"
