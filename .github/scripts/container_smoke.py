"""Smoke-test the container: run inside it (docker run --entrypoint python IMAGE - < this file).
Spawns the server over stdio in demo mode and calls a few tools through a real MCP client."""
import asyncio, json, os
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main() -> None:
    env = {**os.environ, "UNIFI_DEMO": "true", "UNIFI_PROFILE": "angry"}
    async with stdio_client(StdioServerParameters(command="unifi-cloud-mcp", env=env)) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            tools = {t.name for t in (await s.list_tools()).tools}
            assert {"unifi_health", "port_report", "protect_get_all_cameras"} <= tools, sorted(tools)[:10]
            health = (await s.call_tool("unifi_health", {})).structuredContent["result"]
            assert health["ok"] and health["mode"] == "demo", health
            ports = (await s.call_tool("port_report", {})).structuredContent["result"]
            assert [p["port"] for p in ports["slow_copper_links"]] == [7], ports
            snap = await s.call_tool("protect_get_camera_snapshot", {"id": "00000009-0000-4000-8000-000000000001"})
            assert snap.content[0].type == "image", snap
            print(json.dumps({"tools": len(tools), "mode": health["mode"], "ok": True}))


asyncio.run(main())
