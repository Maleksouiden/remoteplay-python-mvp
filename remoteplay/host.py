import argparse
import asyncio
import json
import secrets
import string
from aiohttp import ClientSession, WSMsgType
from aiortc import RTCPeerConnection, RTCSessionDescription, RTCConfiguration, RTCIceServer
from remoteplay.capture import RegionCaptureTrack
from remoteplay.input_win import send_key, release_all

def make_room():
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(8))

async def run(args):
    room = args.room or make_room()
    print(f"\nRemotePlay host | Room code: {room}")
    print("Share this code only with the person you want to play with.")
    print("Keep the game window visible inside the capture rectangle.")
    print(f"Capture rectangle: left={args.left}, top={args.top}, width={args.width}, height={args.height}")
    print("Waiting for your friend...")

    ice = [RTCIceServer(urls=["stun:stun.l.google.com:19302"])]
    pc = RTCPeerConnection(RTCConfiguration(iceServers=ice))
    pressed = set()
    pc.addTrack(RegionCaptureTrack(args.left, args.top, args.width, args.height, args.fps))

    input_channel = pc.createDataChannel("input")

    @input_channel.on("message")
    def on_input_message(message):
        try:
            data = json.loads(message)
            if data.get("type") != "key":
                return
            key, down = data.get("key"), data.get("down")
            if key not in ("w", "a", "s", "d", "up", "down", "left", "right", "space", "enter"):
                return
            if not isinstance(down, bool):
                return
            if down:
                if key not in pressed and send_key(key, True):
                    pressed.add(key)
            elif key in pressed:
                send_key(key, False)
                pressed.discard(key)
        except Exception as exc:
            print("Ignored malformed input:", exc)

    async with ClientSession() as session:
        async with session.ws_connect(f"{args.signaling.rstrip('/')}/ws/{room}?role=host") as ws:
            print("Connected to signaling server.")
            try:
                async for msg in ws:
                    if msg.type != WSMsgType.TEXT:
                        continue
                    data = json.loads(msg.data)
                    if data.get("type") == "peer_joined":
                        print("\nFriend connected.")
                        approval = await asyncio.to_thread(input, "Allow this friend to control the game? [y/N] ")
                        if approval.strip().lower() != "y":
                            print("Connection rejected.")
                            await ws.send_json({"type": "rejected"})
                            continue
                        offer = await pc.createOffer()
                        await pc.setLocalDescription(offer)
                        await ws.send_json({"type": "offer", "sdp": pc.localDescription.sdp,
                                             "description_type": pc.localDescription.type})
                    elif data.get("type") == "answer":
                        await pc.setRemoteDescription(RTCSessionDescription(
                            sdp=data["sdp"], type=data["description_type"]))
                        print("Peer-to-peer session established. Press Ctrl+C to stop.")
                    elif data.get("type") == "peer_left":
                        print("Friend disconnected.")
                        release_all(pressed)
                    elif data.get("type") == "rejected":
                        print("Host rejected the connection.")
            finally:
                release_all(pressed)
                await pc.close()

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="RemotePlay host")
    p.add_argument("--signaling", default="ws://127.0.0.1:8765", help="Signaling WebSocket base URL")
    p.add_argument("--room", default="", help="Optional room code; generated if omitted")
    p.add_argument("--left", type=int, default=0)
    p.add_argument("--top", type=int, default=0)
    p.add_argument("--width", type=int, default=1280)
    p.add_argument("--height", type=int, default=720)
    p.add_argument("--fps", type=int, default=30)
    asyncio.run(run(p.parse_args()))
