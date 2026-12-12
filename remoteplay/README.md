# RemotePlay V2

Windows remote-play app for hosting a browser game and inviting a friend over the Internet.

The host captures a game window, encodes it with NVIDIA NVENC when an RTX GPU and FFmpeg are available, and sends the video over WebRTC. The guest watches the stream and sends a restricted keyboard profile back to the host.

## Features

- Automatic game-window detection, with Fireboy and Watergirl preferred when that title is open.
- PySide6 desktop interface for hosting and joining.
- Automatic room creation and QR invitation.
- RTX NVENC hardware encoding, with software H.264 fallback.
- Adjustable resolution, FPS and bitrate.
- Built-in STUN/TURN settings.
- Separate keyboard profiles for the host player and the guest player.
- Windows installer.

## Run from source

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python app.py
```

Open Fireboy and Watergirl, click **Start hosting**, then **Create room**. Share the room code or QR invitation. The host must approve the guest.

For a first test on one PC, the app starts a local signaling server automatically when the signaling URL is `ws://127.0.0.1:8765`.

## Internet play

1. Deploy `signaling_server.py` on a public server behind HTTPS/WSS.
2. Put that `wss://` URL in Settings.
3. Add a TURN URL, username and password in Settings. STUN alone cannot cross every router.

## Keyboard profiles

- Fireboy: arrow keys, Space and Enter.
- Watergirl: WASD, Space and Enter.
- All game keys: both sets.

The host keeps the physical keyboard. The guest can send only the keys in the selected guest profile.

## Build the installer

```powershell
.\build_installer.ps1
```

This creates `dist\RemotePlay-Setup.exe`. The build copies `ffmpeg.exe` next to the app when FFmpeg is installed, so NVENC can run on the RTX GPU.

## Security

- Share invitations only with a trusted friend.
- Keep host approval enabled.
- Use `wss://` and expiring TURN credentials for public play.
- Do not run the host as Administrator.
