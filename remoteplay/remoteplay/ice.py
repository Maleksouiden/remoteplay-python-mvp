"""Build WebRTC ICE server lists from saved settings."""
from __future__ import annotations

from aiortc import RTCConfiguration, RTCIceServer


def ice_configuration(settings: dict) -> RTCConfiguration:
    servers: list[RTCIceServer] = []
    stun = (settings.get("stun") or "").strip()
    if stun:
        servers.append(RTCIceServer(urls=[stun]))
    turn_url = (settings.get("turn_url") or "").strip()
    if turn_url:
        servers.append(
            RTCIceServer(
                urls=[turn_url],
                username=(settings.get("turn_username") or "").strip() or None,
                credential=(settings.get("turn_password") or "").strip() or None,
            )
        )
    return RTCConfiguration(iceServers=servers)
