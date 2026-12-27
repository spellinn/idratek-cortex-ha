"""Client wire-format tests against a real local HTTP server (405 regression)."""

from __future__ import annotations

from aiohttp import ClientSession, web
import pytest

from custom_components.idratek_cortex.api import CortexApiError, CortexClient


@pytest.fixture
async def server(socket_enabled, aiohttp_server):
    seen: list[tuple[str, str, str | None]] = []

    async def handler(request: web.Request) -> web.Response:
        seen.append((request.method, request.raw_path, request.headers.get("Authorization")))
        # Mimic Cortex: POST to /Ports/<id>/<port> is the read form and is refused.
        if request.method == "POST" and request.path.count("/") >= 6:
            return web.Response(status=405)
        return web.json_response({})

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", handler)
    srv = await aiohttp_server(app)
    srv.seen = seen
    return srv


@pytest.fixture
async def client(server):
    async with ClientSession() as session:
        yield CortexClient(session, "127.0.0.1", server.port, "ha", "pw")


async def test_write_port_uses_named_form_first(client, server) -> None:
    await client.write_port_value("188", 10, 63, name="Lounge Dimmer", description="Set Dimmer ON Value")
    method, path, auth = server.seen[-1]
    assert (method, path) == (
        "POST",
        "/api/v1/json/objects/Lounge%20Dimmer?Set%20Dimmer%20ON%20Value=63",
    )
    assert auth == "Basic aGE6cHc="


async def test_write_port_without_name_uses_ports_form(client, server) -> None:
    await client.write_port_value("42", 31, 21.5)
    assert server.seen[-1][:2] == ("POST", "/api/v1/json/Ports/42?31=21.5")


async def test_write_port_falls_back_when_cortex_returns_405(socket_enabled, aiohttp_server) -> None:
    seen: list[str] = []

    async def handler(request: web.Request) -> web.Response:
        seen.append(request.raw_path)
        if "/Ports/" in request.path or "/objects/" in request.path.lower():
            return web.Response(
                status=405,
                text="<CortexAPI><Code>405</Code><Message>GET action required</Message></CortexAPI>",
            )
        return web.json_response({})

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", handler)
    srv = await aiohttp_server(app)
    async with ClientSession() as session:
        cortex = CortexClient(session, "127.0.0.1", srv.port, "ha", "pw")
        await cortex.write_port_value("188", 10, 63, name="Dimmer", description="Set Dimmer ON Value")
        assert seen[-1] == "/api/v1/Objects.json/188?10=63"
        seen.clear()
        await cortex.write_port_value("188", 10, 40, name="Dimmer", description="Set Dimmer ON Value")
        assert seen == ["/api/v1/Objects.json/188?10=40"]  # remembered the working form


async def test_set_property(client, server) -> None:
    await client.set_property("42", "HVACMode", 1)
    assert server.seen[-1][:2] == ("POST", "/api/v1/json/Properties/42?HVACMode=1")


async def test_trigger_spaces_stay_percent_encoded(client, server) -> None:
    await client.trigger("Outside light", "130", "Turn On", 5)
    assert server.seen[-1][:2] == (
        "POST",
        "/api/v1/json/objects/Outside%20light?Turn%20On=1",
    )


async def test_old_port_path_is_refused_by_cortex(client, server) -> None:
    with pytest.raises(CortexApiError):
        await client._request("POST", "/json/Ports/42/31", json_body={})


async def test_press_sends_exactly_one_request(socket_enabled, aiohttp_server) -> None:
    seen: list[tuple[str, str]] = []
    reply: dict = {"status": 200, "text": '{"CortexAPI":{"Code":"200","Message":"OK"}}'}

    async def handler(request: web.Request) -> web.Response:
        seen.append((request.method, request.raw_path))
        return web.Response(status=reply["status"], text=reply["text"])

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", handler)
    srv = await aiohttp_server(app)
    async with ClientSession() as session:
        cortex = CortexClient(session, "127.0.0.1", srv.port, "ha", "pw")
        await cortex.press("404", 8)
        assert seen == [("POST", "/api/v1/json/objects/404?8=1")]

        # An unreadable 2xx reply counts as sent, so nobody presses twice.
        reply["text"] = "<CortexAPI></CortexAPI>"
        await cortex.press("404", 8)

        reply.update(status=404, text="<CortexAPI><Code>404</Code></CortexAPI>")
        with pytest.raises(CortexApiError):
            await cortex.press("404", 999)
        assert len(seen) == 3  # no fallback or retry
