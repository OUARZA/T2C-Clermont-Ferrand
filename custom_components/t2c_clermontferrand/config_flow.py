"""Config flow for T2C Clermont-Ferrand."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
import voluptuous as vol

from .api import T2CClient, T2CDirection, T2CError, T2CRoute, T2CStop
from .const import (
    CONF_DEPARTURE_LIMIT,
    CONF_DIRECTION_ID,
    CONF_DIRECTION_NAME,
    CONF_LINE_COLOR,
    CONF_LINE_ID,
    CONF_LINE_NAME,
    CONF_LINE_TEXT_COLOR,
    CONF_STOP_ID,
    CONF_STOP_NAME,
    CONF_STOPS,
    CONF_TERMINI,
    DEFAULT_DEPARTURE_LIMIT,
    DOMAIN,
    MAX_DEPARTURE_LIMIT,
    MIN_DEPARTURE_LIMIT,
)

_LOGGER = logging.getLogger(__name__)


class T2CClermontFerrandConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for T2C Clermont-Ferrand."""

    VERSION = 1

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return the options flow."""
        return T2CClermontFerrandOptionsFlow(config_entry)

    def __init__(self) -> None:
        """Initialize the flow."""
        self._routes: dict[str, T2CRoute] = {}
        self._directions: dict[str, T2CDirection] = {}
        self._stops: dict[str, T2CStop] = {}
        self._route_id: str | None = None
        self._direction_id: str | None = None
        self._stop_id: str | None = None
        self._termini: list[str] = []

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Select the T2C line."""
        errors: dict[str, str] = {}

        if user_input is not None:
            self._route_id = user_input[CONF_LINE_ID]
            return await self.async_step_direction()

        try:
            routes = await self._async_get_routes()
        except T2CError:
            _LOGGER.exception("Unable to load T2C routes")
            errors["base"] = "cannot_connect"
            routes = []

        schema = vol.Schema(
            {
                vol.Required(CONF_LINE_ID): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=route.route_id, label=route.label)
                            for route in routes
                        ],
                    )
                )
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_direction(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Select the T2C direction."""
        errors: dict[str, str] = {}

        if self._route_id is None:
            return await self.async_step_user()

        route = self._routes.get(self._route_id)
        if route is None:
            return self.async_abort(reason="cannot_connect")

        if user_input is not None:
            self._direction_id = user_input[CONF_DIRECTION_ID]
            return await self.async_step_stop()

        try:
            directions = await self._async_get_directions(self._route_id)
        except T2CError:
            _LOGGER.exception(
                "Unable to load T2C directions for route %s",
                self._route_id,
            )
            errors["base"] = "cannot_connect"
            directions = []

        self._directions = {
            direction.direction_id: direction for direction in directions
        }
        schema = vol.Schema(
            {
                vol.Required(CONF_DIRECTION_ID): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(
                                value=direction.direction_id,
                                label=direction.name,
                            )
                            for direction in directions
                        ],
                    )
                )
            }
        )

        return self.async_show_form(
            step_id="direction",
            data_schema=schema,
            errors=errors,
            description_placeholders={"line": route.label},
        )

    async def async_step_stop(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Select the T2C stop."""
        errors: dict[str, str] = {}

        if self._route_id is None:
            return await self.async_step_user()
        if self._direction_id is None:
            return await self.async_step_direction()

        route = self._routes.get(self._route_id)
        direction = self._directions.get(self._direction_id)
        if route is None:
            return self.async_abort(reason="cannot_connect")
        if direction is None:
            return self.async_abort(reason="cannot_connect")

        if user_input is not None:
            self._stop_id = user_input[CONF_STOP_ID]
            return await self.async_step_termini()

        try:
            stops = await self._async_get_stops(self._route_id, self._direction_id)
        except T2CError:
            _LOGGER.exception(
                "Unable to load T2C stops for route %s direction %s",
                self._route_id,
                self._direction_id,
            )
            errors["base"] = "cannot_connect"
            stops = []

        self._stops = {stop.stop_id: stop for stop in stops}
        schema = vol.Schema(
            {
                vol.Required(CONF_STOP_ID): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=stop.stop_id, label=stop.name)
                            for stop in stops
                        ],
                    )
                )
            }
        )

        return self.async_show_form(
            step_id="stop",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "direction": direction.name,
                "line": route.label,
            },
        )

    async def async_step_termini(
        self, user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Optionally select the headsigns to keep."""
        if self._route_id is None or self._direction_id is None or self._stop_id is None:
            return await self.async_step_user()
        if user_input is not None:
            self._termini = user_input.get(CONF_TERMINI, [])
            return await self.async_step_departures()
        try:
            choices = await self._async_get_termini(
                self._route_id, self._direction_id, self._stop_id
            )
        except T2CError:
            _LOGGER.exception("Unable to load terminus options")
            return self.async_show_form(step_id="termini", errors={"base": "cannot_connect"})
        return self.async_show_form(
            step_id="termini",
            data_schema=vol.Schema({
                vol.Optional(CONF_TERMINI, default=[]): SelectSelector(
                    SelectSelectorConfig(
                        options=[SelectOptionDict(value=x, label=x) for x in choices],
                        multiple=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                )
            }),
        )

    async def async_step_departures(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Select how many upcoming departures should be exposed."""
        if self._route_id is None:
            return await self.async_step_user()
        if self._direction_id is None:
            return await self.async_step_direction()
        if self._stop_id is None:
            return await self.async_step_stop()

        route = self._routes.get(self._route_id)
        direction = self._directions.get(self._direction_id)
        stop = self._stops.get(self._stop_id)

        if route is None or direction is None or stop is None:
            return self.async_abort(reason="cannot_connect")

        if user_input is not None:
            departure_limit = user_input[CONF_DEPARTURE_LIMIT]
            stop_config = {
                CONF_LINE_ID: route.route_id,
                CONF_LINE_NAME: route.short_name,
                CONF_LINE_COLOR: route.color,
                CONF_LINE_TEXT_COLOR: route.text_color,
                CONF_DIRECTION_ID: direction.direction_id,
                CONF_DIRECTION_NAME: direction.name,
                CONF_STOP_ID: stop.stop_id,
                CONF_STOP_NAME: stop.name,
                CONF_DEPARTURE_LIMIT: departure_limit,
                CONF_TERMINI: self._termini,
            }
            stop_key = _stop_key(stop_config)
            existing_entry = self._find_existing_hub_entry()

            if existing_entry is not None:
                configured_stops = _configured_stops(existing_entry.data)
                already_configured = any(
                    _stop_key(configured) == stop_key
                    for configured in configured_stops
                )
                if already_configured:
                    return self.async_abort(reason="already_configured")

                self.hass.config_entries.async_update_entry(
                    existing_entry,
                    data={
                        **existing_entry.data,
                        CONF_STOPS: [*configured_stops, stop_config],
                    },
                )
                self.hass.async_create_task(
                    self.hass.config_entries.async_reload(existing_entry.entry_id)
                )
                return self.async_abort(reason="stop_added")

            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()

            return self.async_create_entry(
                title=_format_entry_title(),
                data={CONF_STOPS: [stop_config]},
            )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_DEPARTURE_LIMIT,
                    default=DEFAULT_DEPARTURE_LIMIT,
                ): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_DEPARTURE_LIMIT, max=MAX_DEPARTURE_LIMIT),
                )
            }
        )

        return self.async_show_form(
            step_id="departures",
            data_schema=schema,
            description_placeholders={
                "direction": direction.name,
                "line": route.label,
                "stop": stop.name,
            },
        )

    async def _async_get_routes(self) -> list[T2CRoute]:
        """Load route options."""
        client = T2CClient(async_get_clientsession(self.hass))
        routes = await client.async_get_routes()
        self._routes = {route.route_id: route for route in routes}
        return routes

    async def _async_get_directions(self, route_id: str) -> list[T2CDirection]:
        """Load direction options."""
        client = T2CClient(async_get_clientsession(self.hass))
        return await client.async_get_directions_for_route(route_id)

    async def _async_get_stops(
        self,
        route_id: str,
        direction_id: str,
    ) -> list[T2CStop]:
        """Load stop options."""
        client = T2CClient(async_get_clientsession(self.hass))
        return await client.async_get_stops_for_direction(route_id, direction_id)

    async def _async_get_termini(
        self, route_id: str, direction_id: str, stop_id: str
    ) -> list[str]:
        """Load termini for trips serving the stop."""
        client = T2CClient(async_get_clientsession(self.hass))
        return await client.async_get_termini_for_stop(route_id, direction_id, stop_id)

    def _find_existing_hub_entry(self) -> config_entries.ConfigEntry | None:
        """Return the existing hub config entry if it exists."""
        for entry in self._async_current_entries():
            if entry.unique_id == DOMAIN or CONF_STOPS in entry.data:
                return entry
        return None


class T2CClermontFerrandOptionsFlow(config_entries.OptionsFlow):
    """Handle options for T2C Clermont-Ferrand."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        """Initialize the options flow."""
        self._config_entry = config_entry

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Manage configured stops."""
        if not _configured_stops(self._config_entry.data):
            return self.async_abort(reason="no_stops")
        if user_input is not None:
            if user_input["action"] == "edit":
                return await self.async_step_edit_stop()
            return await self.async_step_remove_stop()
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({vol.Required("action"): SelectSelector(
                SelectSelectorConfig(options=[
                    SelectOptionDict(value="edit", label="Modifier les terminus"),
                    SelectOptionDict(value="remove", label="Supprimer un arrêt"),
                ])
            )}),
        )

    async def async_step_edit_stop(
        self, user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Choose the stop to modify."""
        configured_stops = _configured_stops(self._config_entry.data)
        if user_input is not None:
            self._edit_stop_key = user_input["stop_key"]
            return await self.async_step_edit_termini()
        return self.async_show_form(
            step_id="edit_stop",
            data_schema=vol.Schema({vol.Required("stop_key"): SelectSelector(
                SelectSelectorConfig(options=[
                    SelectOptionDict(value=_stop_key(x), label=_format_stop_label(x))
                    for x in configured_stops
                ])
            )}),
        )

    async def async_step_edit_termini(
        self, user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Edit the selected terminus filter without changing entity IDs."""
        configured_stops = _configured_stops(self._config_entry.data)
        selected = next(
            (x for x in configured_stops if _stop_key(x) == self._edit_stop_key),
            None,
        )
        if selected is None:
            return self.async_abort(reason="no_stops")
        if user_input is not None:
            selected[CONF_TERMINI] = user_input.get(CONF_TERMINI, [])
            self.hass.config_entries.async_update_entry(
                self._config_entry,
                data={**self._config_entry.data, CONF_STOPS: configured_stops},
            )
            self.hass.async_create_task(
                self.hass.config_entries.async_reload(self._config_entry.entry_id)
            )
            return self.async_create_entry(title="", data={})
        try:
            client = T2CClient(async_get_clientsession(self.hass))
            choices = await client.async_get_termini_for_stop(
                str(selected[CONF_LINE_ID]), str(selected[CONF_DIRECTION_ID]),
                str(selected[CONF_STOP_ID]),
            )
        except T2CError:
            _LOGGER.exception("Unable to load terminus options")
            return self.async_show_form(step_id="edit_termini", errors={"base": "cannot_connect"})
        selected_termini = list(selected.get(CONF_TERMINI) or [])
        for value in selected_termini:
            if value not in choices:
                choices.append(value)
        return self.async_show_form(
            step_id="edit_termini",
            data_schema=vol.Schema({
                vol.Optional(CONF_TERMINI, default=selected_termini): SelectSelector(
                    SelectSelectorConfig(
                        options=[SelectOptionDict(value=x, label=x) for x in choices],
                        multiple=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                )
            }),
        )

    async def async_step_remove_stop(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Remove one configured stop from the hub entry."""
        configured_stops = _configured_stops(self._config_entry.data)

        if not configured_stops:
            return self.async_abort(reason="no_stops")

        stop_options = [
            SelectOptionDict(
                value=_stop_key(stop),
                label=_format_stop_label(stop),
            )
            for stop in configured_stops
        ]

        if user_input is not None:
            stop_key = user_input["stop_key"]
            updated_stops = [
                stop for stop in configured_stops if _stop_key(stop) != stop_key
            ]

            self.hass.config_entries.async_update_entry(
                self._config_entry,
                data={
                    **self._config_entry.data,
                    CONF_STOPS: updated_stops,
                },
            )
            self.hass.async_create_task(
                self.hass.config_entries.async_reload(self._config_entry.entry_id)
            )
            return self.async_create_entry(title="", data={})

        schema = vol.Schema(
            {
                vol.Required("stop_key"): SelectSelector(
                    SelectSelectorConfig(options=stop_options)
                )
            }
        )

        return self.async_show_form(
            step_id="remove_stop",
            data_schema=schema,
        )


def _format_entry_title() -> str:
    """Format the Home Assistant config entry title."""
    return "T2C - Clermont-Ferrand"


def _configured_stops(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return configured stops from a config entry data dict."""
    stops = data.get(CONF_STOPS)
    if isinstance(stops, list):
        return [dict(stop) for stop in stops if isinstance(stop, dict)]
    return [dict(data)]


def _stop_key(stop_data: dict[str, Any]) -> str:
    """Return a stable key for a selected line, direction and stop."""
    return "_".join(
        str(stop_data.get(key, ""))
        for key in (CONF_LINE_ID, CONF_DIRECTION_ID, CONF_STOP_ID)
    )


def _format_stop_label(stop_data: dict[str, Any]) -> str:
    """Return a readable label for a configured stop."""
    return (
        f"Ligne {stop_data.get(CONF_LINE_NAME, '?')} - "
        f"Direction {stop_data.get(CONF_DIRECTION_NAME, '?')} - "
        f"Arrêt {stop_data.get(CONF_STOP_NAME, '?')}"
    )
