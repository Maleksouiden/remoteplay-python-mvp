import argparse
import asyncio
import json
import pygame
from aiohttp import ClientSession, WSMsgType
from aiortc import RTCPeerConnection, RTCSessionDescription, RTCConfiguration, RTCIceServer

KEY_MAP = {
    pygame.K_w: "w", pygame.K_a: "a", pygame.K_s: "s", pygame.K_d: "d",
    pygame.K_UP: "up", pygame.K_DOWN: "down", pygame.K_LEFT: "left",
    pygame.K_RIGHT: "right", pygame.K_SPACE: "space", pygame.K_RETURN: "enter",
}

async def run(args):
    pygame.init()
    screen = pygame.display.set_mode((1280, 720), pygame.RESIZABLE)
    pygame.display.set_caption("RemotePlay — Connected game")
    clock = pygame.time.Clock()
    latest_frame = None
    connected = asyncio.Event()
    channel_holder = {"channel": None}
    pressed = set()

    ice = [RTCIceServer(urls=["stun:stun.l.google.com:19302"])]
    pc = RTCPeerConnection(RTCConfiguration(iceServers=ice))

    @pc.on("track")
    def on_track(track):
        async def receive():
            nonlocal latest_frame
            while True:
                frame = await track.recv()
                latest_frame = frame.to_ndarray(format="rgb24")
        asyncio.create_task(receive())

    @pc.on("datachannel")
    def on_datachannel(channel):
        channel_holder["channel"] = channel
        @channel.on("open")
        def on_open():
            connected.set()

    async with ClientSession() as session:
        async with session.ws_connect(f"{args.signaling.rstrip('/')}/ws/{args.room}?role=client") as ws:
            print("Connected. Waiting for host offer...")
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)
                if data.get("type") == "offer":
                    await pc.setRemoteDescription(RTCSessionDescription(
                        sdp=data["sdp"], type=data["description_type"]))
                    answer = await pc.createAnswer()
                    await pc.setLocalDescription(answer)
                    await ws.send_json({"type": "answer", "sdp": pc.localDescription.sdp,
                                        "description_type": pc.localDescription.type})
                    break
                if data.get("type") == "rejected":
                    raise RuntimeError("The host rejected the connection.")

            # Keep signaling socket open while the peer connection runs.
            async def signaling_watch():
                async for msg in ws:
                    if msg.type == WSMsgType.TEXT and json.loads(msg.data).get("type") == "peer_left":
                        print("Host disconnected.")
                        break

            watcher = asyncio.create_task(signaling_watch())
            print("Starting game viewer. Click the game window to send keyboard input.")
            running = True
            try:
                while running:
                    for event in pygame.event.get():
                        if event.type == pygame.QUIT:
                            running = False
                        elif event.type in (pygame.KEYDOWN, pygame.KEYUP):
                            key = KEY_MAP.get(event.key)
                            channel = channel_holder["channel"]
                            if key and channel and channel.readyState == "open":
                                down = event.type == pygame.KEYDOWN
                                channel.send(json.dumps({"type": "key", "key": key, "down": down}))
                                if down:
                                    pressed.add(key)
                                else:
                                    pressed.discard(key)
                    if latest_frame is not None:
                        surface = pygame.surfarray.make_surface(latest_frame.swapaxes(0, 1))
                        surface = pygame.transform.smoothscale(surface, screen.get_size())
                        screen.blit(surface, (0, 0))
                    else:
                        screen.fill((20, 24, 32))
                        font = pygame.font.Font(None, 36)
                        label = font.render("Connecting to host...", True, (240, 240, 240))
                        screen.blit(label, (30, 30))
                    pygame.display.flip()
                    clock.tick(60)
                    await asyncio.sleep(0)
            finally:
                channel = channel_holder["channel"]
                if channel and channel.readyState == "open":
                    for key in list(pressed):
                        channel.send(json.dumps({"type": "key", "key": key, "down": False}))
                watcher.cancel()
                await pc.close()
    pygame.quit()

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="RemotePlay client")
    p.add_argument("room", help="Room code provided by the host")
    p.add_argument("--signaling", default="ws://127.0.0.1:8765", help="Signaling WebSocket base URL")
    asyncio.run(run(p.parse_args()))
