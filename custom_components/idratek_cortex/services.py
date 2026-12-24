"""Actions of the Idratek Cortex integration."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import service

from .const import DEFAULT_DIM_STEP, DOMAIN


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the dimmer actions."""
    for name in ("dim_up", "dim_down"):
        service.async_register_platform_entity_service(
            hass,
            DOMAIN,
            name,
            entity_domain=LIGHT_DOMAIN,
            schema={
                vol.Optional("step", default=DEFAULT_DIM_STEP): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=100)
                )
            },
            func=f"async_{name}",
        )
