"""Minimal WebSocket signaling relay. Deploy on a public server with HTTPS/WSS."""
import asyncio
from aiohttp import web

rooms = {}
lock = asyncio.Lock()

async def websocket_handler(request):
    room = request.match_info["room"]
    role = request.query.get("role")
    if role not in ("host", "client") or not room or len(room) > 40:
        return web.Response(status=400, text="Invalid room or role")

    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=64 * 1024)
    await ws.prepare(request)

    async with lock:
        peers = rooms.setdefault(room, {})
        if role in peers:
            await ws.send_json({"type": "error", "message": f"{role} already connected"})
            await ws.close()
            return ws
        peers[role] = ws
        other_role = "client" if role == "host" else "host"
        other = peers.get(other_role)

    if other is not None and not other.closed:
        await other.send_json({"type": "peer_joined", "role": role})

    try:
        async for msg in ws:
            if msg.type == web.WSMsgType.TEXT:
                async with lock:
                    other = rooms.get(room, {}).get("client" if role == "host" else "host")
                if other is not None and not other.closed:
                    await other.send_str(msg.data)
            elif msg.type == web.WSMsgType.ERROR:
                break
    finally:
        async with lock:
            peers = rooms.get(room, {})
            if peers.get(role) is ws:
                peers.pop(role, None)
            other = peers.get("client" if role == "host" else "host")
            if other is not None and not other.closed:
                await other.send_json({"type": "peer_left"})
            if not peers:
                rooms.pop(room, None)
    return ws

app = web.Application()
app.router.add_get("/ws/{room}", websocket_handler)

if __name__ == "__main__":
    # Put this behind a TLS reverse proxy for public Internet use.
    web.run_app(app, host="0.0.0.0", port=8765)
