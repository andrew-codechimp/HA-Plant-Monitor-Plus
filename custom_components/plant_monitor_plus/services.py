"""Service registration for plant_monitor_plus."""

from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING, cast

import probatio

from homeassistant.const import ATTR_NAME, CommonServiceArgument
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    selector,
    service,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_MOISTURE_MAXIMUM,
    CONF_MOISTURE_MINIMUM,
    DOMAIN,
    REASON_TOO_DRY,
    REASON_TOO_WET,
    SERVICE_ATTR_DEVICE_ID,
    SERVICE_ATTR_LAST_WATERED,
    SERVICE_ATTR_LAST_WATERED_DAYS,
    SERVICE_ATTR_MOISTURE_CURRENT,
    SERVICE_ATTR_MOISTURE_MAXIMUM,
    SERVICE_ATTR_MOISTURE_MINIMUM,
    SERVICE_ATTR_MOISTURE_PROBLEM,
    SERVICE_ATTR_MOISTURE_PROBLEM_LAST_MODIFIED,
    SERVICE_ATTR_MOISTURE_REASON,
    SERVICE_ATTR_PLANTS,
    SERVICE_ATTR_UNAVAILABLE,
)

if TYPE_CHECKING:
    from custom_components.plant_monitor_plus.runtime import PlantMonitorPlusRuntime

    from .runtime import PlantMonitorPlusConfigEntry


class PlantMonitorPlusService(StrEnum):
    """Service names for Plant Monitor Plus."""

    GET_PLANT_SUMMARY = "get_plant_summary"
    SET_PLANT_THRESHOLDS = "set_plant_thresholds"
    SET_PLANT_WATERED = "set_plant_watered"


class PlantMonitorPlusServiceArgument(StrEnum):
    """Service argument names for Plant Monitor Plus."""

    DATETIME = "datetime"
    MOISTURE_MAXIMUM = "moisture_maximum"
    MOISTURE_MINIMUM = "moisture_minimum"


SERVICE_ATTR_CONFIG_ENTRY_ID = "config_entry_id"

SERVICE_SET_PLANT_THRESHOLDS_SCHEMA = probatio.Schema(
    {
        probatio.Required(CommonServiceArgument.CONFIG_ENTRY_ID): cv.string,
        probatio.Optional(
            PlantMonitorPlusServiceArgument.MOISTURE_MINIMUM
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0, max=100, mode=selector.NumberSelectorMode.SLIDER
            )
        ),
        probatio.Optional(
            PlantMonitorPlusServiceArgument.MOISTURE_MAXIMUM
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0, max=100, mode=selector.NumberSelectorMode.SLIDER
            )
        ),
    },
)

SERVICE_SET_PLANT_WATERED_SCHEMA = probatio.Schema(
    {
        probatio.Required(CommonServiceArgument.CONFIG_ENTRY_ID): cv.string,
        probatio.Optional(PlantMonitorPlusServiceArgument.DATETIME): cv.string,
    },
)


def get_plant_summary(
    hass: HomeAssistant,
    _service_call: ServiceCall,
) -> ServiceResponse:
    """Return plant summary details and category lists."""
    plants: list[dict[str, object]] = []
    too_dry: list[str] = []
    too_wet: list[str] = []
    unavailable: list[str] = []

    device_registry = dr.async_get(hass)

    for config_entry in hass.config_entries.async_entries(DOMAIN):
        if config_entry.disabled_by is not None:
            continue

        runtime_data = getattr(config_entry, "runtime_data", None)
        if runtime_data is None:
            continue
        runtime = cast("PlantMonitorPlusRuntime", runtime_data)

        # Get the device_id from the device registry
        device_id: str | None = None
        devices: list[dr.DeviceEntry] = dr.async_entries_for_config_entry(
            device_registry, config_entry.entry_id
        )

        assert devices is not None, "Devices should not be None"
        assert len(devices) == 1, "There should be only one device for the config entry"

        device = devices[0]
        if device.disabled:
            continue

        device_id = device.id

        evaluation = runtime.evaluate_moisture(hass)
        if not evaluation.available:
            unavailable.append(runtime.name)
        elif evaluation.reason == REASON_TOO_DRY:
            too_dry.append(runtime.name)
        elif evaluation.reason == REASON_TOO_WET:
            too_wet.append(runtime.name)

        moisture_problem_last_modified = runtime.moisture_problem_last_modified
        last_watered = runtime.last_watered
        plants.append(
            {
                ATTR_NAME: runtime.name,
                SERVICE_ATTR_CONFIG_ENTRY_ID: config_entry.entry_id,
                SERVICE_ATTR_DEVICE_ID: device_id,
                SERVICE_ATTR_MOISTURE_CURRENT: evaluation.value,
                SERVICE_ATTR_MOISTURE_MINIMUM: evaluation.minimum_value,
                SERVICE_ATTR_MOISTURE_MAXIMUM: evaluation.maximum_value,
                SERVICE_ATTR_MOISTURE_PROBLEM: evaluation.problem,
                SERVICE_ATTR_MOISTURE_REASON: evaluation.reason,
                SERVICE_ATTR_MOISTURE_PROBLEM_LAST_MODIFIED: (
                    moisture_problem_last_modified.isoformat()
                    if moisture_problem_last_modified
                    else None
                ),
                SERVICE_ATTR_LAST_WATERED: (
                    last_watered.isoformat() if last_watered else None
                ),
                SERVICE_ATTR_LAST_WATERED_DAYS: runtime.last_watered_days,
            }
        )

    return cast(
        "ServiceResponse",
        {
            REASON_TOO_DRY: too_dry,
            REASON_TOO_WET: too_wet,
            SERVICE_ATTR_UNAVAILABLE: unavailable,
            SERVICE_ATTR_PLANTS: plants,
        },
    )


async def async_set_plant_thresholds(
    hass: HomeAssistant,
    service_call: ServiceCall,
) -> None:
    """Set thresholds for a plant."""
    entry: PlantMonitorPlusConfigEntry = service.async_get_config_entry(
        service_call.hass,
        DOMAIN,
        service_call.data[CommonServiceArgument.CONFIG_ENTRY_ID],
    )

    new_options = entry.options.copy()

    if (
        moisture_min := service_call.data.get(
            PlantMonitorPlusServiceArgument.MOISTURE_MINIMUM
        )
    ) is not None:
        new_options[CONF_MOISTURE_MINIMUM] = moisture_min

    if (
        moisture_max := service_call.data.get(
            PlantMonitorPlusServiceArgument.MOISTURE_MAXIMUM
        )
    ) is not None:
        new_options[CONF_MOISTURE_MAXIMUM] = moisture_max

    if hass.config_entries.async_update_entry(entry, options=new_options):
        hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_set_plant_watered(
    hass: HomeAssistant,  # noqa: ARG001
    service_call: ServiceCall,
) -> None:
    """Set the last watered timestamp for a plant."""
    entry: PlantMonitorPlusConfigEntry = service.async_get_config_entry(
        service_call.hass,
        DOMAIN,
        service_call.data[CommonServiceArgument.CONFIG_ENTRY_ID],
    )
    datetime_str: str | None = service_call.data.get(
        PlantMonitorPlusServiceArgument.DATETIME
    )

    # Parse datetime or use current UTC time
    if datetime_str:
        try:
            # Parse as local time and convert to UTC
            local_dt = dt_util.parse_datetime(datetime_str)
            if local_dt is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_datetime",
                )

            # Convert local time to UTC
            utc_dt = dt_util.as_utc(local_dt)
        except ValueError as e:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_datetime"
            ) from e
    else:
        # Use current UTC time
        utc_dt = dt_util.utcnow()

    # Update the timestamp and notify listeners
    await entry.runtime_data.async_set_last_watered(utc_dt)


@callback
async def async_setup_services(hass: HomeAssistant) -> None:
    """Register integration services."""
    if hass.services.has_service(DOMAIN, PlantMonitorPlusService.GET_PLANT_SUMMARY):
        return

    hass.services.async_register(
        DOMAIN,
        PlantMonitorPlusService.GET_PLANT_SUMMARY,
        partial(get_plant_summary, hass),
        supports_response=SupportsResponse.ONLY,
    )

    hass.services.async_register(
        DOMAIN,
        PlantMonitorPlusService.SET_PLANT_THRESHOLDS,
        partial(async_set_plant_thresholds, hass),
        schema=SERVICE_SET_PLANT_THRESHOLDS_SCHEMA,
    )

    hass.services.async_register(
        DOMAIN,
        PlantMonitorPlusService.SET_PLANT_WATERED,
        partial(async_set_plant_watered, hass),
        schema=SERVICE_SET_PLANT_WATERED_SCHEMA,
    )


async def async_unload_services(hass: HomeAssistant) -> None:
    """Unregister integration services."""
    hass.services.async_remove(DOMAIN, PlantMonitorPlusService.GET_PLANT_SUMMARY)
    hass.services.async_remove(DOMAIN, PlantMonitorPlusService.SET_PLANT_THRESHOLDS)
    hass.services.async_remove(DOMAIN, PlantMonitorPlusService.SET_PLANT_WATERED)
