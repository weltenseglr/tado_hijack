"""Exercise the Tado Classic default-duration request without Home Assistant."""

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock


class DefaultDurationTest(unittest.IsolatedAsyncioTestCase):
    async def test_put_uses_the_classic_api_and_indefinite_payload(self):
        path = (
            Path(__file__).parents[1]
            / "custom_components/tado_hijack/helpers/client.py"
        )
        tree = ast.parse(path.read_text())
        method = next(
            n
            for node in tree.body
            if isinstance(node, ast.ClassDef)
            for n in node.body
            if isinstance(n, ast.AsyncFunctionDef)
            and n.name == "set_zone_default_manual"
        )
        namespace = {"HttpMethod": type("HttpMethod", (), {"PUT": "PUT"})}
        exec(
            compile(
                ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])),
                str(path),
                "exec",
            ),
            namespace,
        )
        client = type("Client", (), {})()
        client._home_id = 42
        client._request = AsyncMock()
        await namespace["set_zone_default_manual"](client, 8)
        client._request.assert_awaited_once_with(
            "homes/42/zones/8/defaultOverlay",
            data={"terminationCondition": {"type": "MANUAL"}},
            method="PUT",
        )

    async def test_unresolved_zone_does_not_write(self):
        handler, client, _ = self._handler_for_zone("MANUAL")
        with self.assertRaisesRegex(ValueError, "could not be resolved"):
            await handler(
                SimpleNamespace(data={"entity_id": ["climate.bad", "climate.missing"]})
            )
        client.set_zone_default_manual.assert_not_awaited()

    async def test_failed_readback_stops_and_invalidates_cache(self):
        handler, client, coord = self._handler_for_zone("TADO_MODE")
        with self.assertRaisesRegex(ValueError, "did not confirm"):
            await handler(SimpleNamespace(data={"entity_id": ["climate.bad"]}))
        self.assertNotIn(3, coord._default_termination)
        client.set_zone_default_manual.assert_awaited_once_with(3)

    async def test_verified_write_clears_cached_duration(self):
        handler, client, coord = self._handler_for_zone("MANUAL")
        await handler(SimpleNamespace(data={"entity_id": ["climate.bad"]}))
        self.assertNotIn(3, coord._default_termination)
        client.get_zone_default_overlay.assert_awaited_once_with(3)

    def _handler_for_zone(self, result):
        client = SimpleNamespace(
            set_zone_default_manual=AsyncMock(),
            get_zone_default_overlay=AsyncMock(
                return_value={"terminationCondition": {"type": result}}
            ),
        )

        class Coordinator:
            generation = "classic"

        coord = Coordinator()
        coord._default_termination = {3: {"type": "TADO_MODE"}}
        coord.client = client
        handler, _ = self._handler({coord: [3]})
        return handler, client, coord

    def _handler(self, mapping):
        path = Path(__file__).parents[1] / "custom_components/tado_hijack/services.py"
        tree = ast.parse(path.read_text())
        method = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.AsyncFunctionDef)
            and n.name == "handle_set_default_manual_duration"
        )
        dummy_client = SimpleNamespace(set_zone_default_manual=AsyncMock())
        namespace = {
            "ServiceCall": object,
            "ServiceValidationError": ValueError,
            "GEN_X": "x",
            "hass": object(),
            "_coord_zones_for_entities": lambda *args: mapping,
        }
        exec(
            compile(
                ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])),
                str(path),
                "exec",
            ),
            namespace,
        )
        return namespace["handle_set_default_manual_duration"], dummy_client


if __name__ == "__main__":
    unittest.main()
