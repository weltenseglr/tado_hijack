"""Tests for the default duration of device-originated overrides."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.exceptions import ServiceValidationError
from tadoasync.const import HttpMethod

from custom_components.tado_hijack import services
from custom_components.tado_hijack.helpers.client import TadoHijackClient


def test_client_writes_the_classic_default_overlay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = object.__new__(TadoHijackClient)
    client._home_id = 42
    request = AsyncMock()
    monkeypatch.setattr(client, "_request", request)

    asyncio.run(client.set_zone_default_manual(8))

    request.assert_awaited_once_with(
        "homes/42/zones/8/defaultOverlay",
        data={"terminationCondition": {"type": "MANUAL"}},
        method=HttpMethod.PUT,
    )


def _handler(monkeypatch: pytest.MonkeyPatch, mapping: dict[Any, list[int]]) -> Any:
    register = Mock()
    hass = SimpleNamespace(data={}, services=SimpleNamespace(async_register=register))
    monkeypatch.setattr(services, "_coord_zones_for_entities", lambda *_args: mapping)
    asyncio.run(services.async_setup_services(cast(Any, hass)))
    return next(
        call.args[2]
        for call in register.call_args_list
        if call.args[1] == "set_default_manual_duration"
    )


def _coordinator(readback: str = "MANUAL", generation: str = "classic") -> Any:
    class Coordinator:
        def __init__(self) -> None:
            self.generation = generation
            self._default_termination = {3: {"type": "TADO_MODE"}}
            self.client = SimpleNamespace(
                set_zone_default_manual=AsyncMock(),
                get_zone_default_overlay=AsyncMock(
                    return_value={"terminationCondition": {"type": readback}}
                ),
            )

    return Coordinator()


def test_all_targets_validated_before_writing(monkeypatch: pytest.MonkeyPatch) -> None:
    coord = _coordinator()
    handler = _handler(monkeypatch, {coord: [3]})
    call = SimpleNamespace(data={"entity_id": ["climate.bad", "climate.missing"]})
    with pytest.raises(ServiceValidationError, match="could not be resolved"):
        asyncio.run(handler(call))
    coord.client.set_zone_default_manual.assert_not_awaited()


def test_tado_x_rejected_before_writing(monkeypatch: pytest.MonkeyPatch) -> None:
    coord = _coordinator(generation="x")
    handler = _handler(monkeypatch, {coord: [3]})
    with pytest.raises(ServiceValidationError, match="Tado Classic"):
        asyncio.run(handler(SimpleNamespace(data={"entity_id": ["climate.bad"]})))
    coord.client.set_zone_default_manual.assert_not_awaited()


def test_successful_write_checks_readback_and_clears_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coord = _coordinator()
    handler = _handler(monkeypatch, {coord: [3]})
    asyncio.run(handler(SimpleNamespace(data={"entity_id": ["climate.bad"]})))
    coord.client.set_zone_default_manual.assert_awaited_once_with(3)
    coord.client.get_zone_default_overlay.assert_awaited_once_with(3)
    assert 3 not in coord._default_termination


def test_multiple_zones_are_written_and_verified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coord = _coordinator()
    coord._default_termination[4] = {"type": "TADO_MODE"}
    handler = _handler(monkeypatch, {coord: [3, 4]})
    asyncio.run(
        handler(SimpleNamespace(data={"entity_id": ["climate.bad", "climate.kitchen"]}))
    )
    assert [
        call.args[0] for call in coord.client.set_zone_default_manual.await_args_list
    ] == [3, 4]
    assert [
        call.args[0] for call in coord.client.get_zone_default_overlay.await_args_list
    ] == [3, 4]
    assert not coord._default_termination


def test_failed_write_does_not_leave_a_stale_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coord = _coordinator()
    coord.client.set_zone_default_manual.side_effect = TimeoutError("write timed out")
    handler = _handler(monkeypatch, {coord: [3]})
    with pytest.raises(TimeoutError):
        asyncio.run(handler(SimpleNamespace(data={"entity_id": ["climate.bad"]})))
    assert 3 not in coord._default_termination


def test_failed_readback_raises_and_clears_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coord = _coordinator(readback="TADO_MODE")
    handler = _handler(monkeypatch, {coord: [3]})
    with pytest.raises(ServiceValidationError, match="did not confirm"):
        asyncio.run(handler(SimpleNamespace(data={"entity_id": ["climate.bad"]})))
    assert 3 not in coord._default_termination
