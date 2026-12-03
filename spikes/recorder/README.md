# iPhone recorder spike

Milestone B, throwaway. Question: **can Safari on an iPhone record a 2-hour lecture
without losing audio?** If not, the pilot needs a native iOS wrapper (blueprint
section 13, risk 1).

The phone page captures the microphone with an AudioWorklet at 16 kHz mono PCM16, sends
100 ms frames (4-byte sequence number + PCM) over a WebSocket, keeps every
unacknowledged frame in IndexedDB, resends after reconnecting, holds a Screen Wake Lock
and logs every interruption. The server writes `out/<session>/audio.wav` and
`out/<session>/gaps.json`.

## Run

```powershell
cd spikes/recorder
uv sync
uv run recorder-spike            # http://127.0.0.1:8765
```

Safari only allows the microphone on HTTPS, and the Wi-Fi → 4G test needs a public URL,
so expose the server with a Cloudflare quick tunnel (free, no account):

```powershell
winget install Cloudflare.cloudflared
cloudflared tunnel --url http://127.0.0.1:8765
```

Open the printed `https://….trycloudflare.com` address on the iPhone. Anyone with the
URL can reach the page while the tunnel runs: stop it after testing.

Environment: `RECORDER_PORT` (default 8765), `RECORDER_OUT_DIR` (default `out`).

## Reading the results

The page shows frames captured, frames safe on the server, frames buffered on the phone,
seconds not captured, and a live event log. After **Stop** it shows "Recording safe" with
the lost seconds. `gaps.json` lists:

- `network_gaps`: frames that never reached the server (silence in the WAV)
- `capture_gaps`: wall-clock time when the phone captured no audio (screen locked,
  backgrounded, call); detected by comparing captured audio with elapsed time
- `events`: visibility, wake lock, track mute/unmute/ended, audio context state,
  WebSocket closes, resends, with timestamps

If the page is closed mid-recording, reopening it offers **Upload N buffered frames**.

## 2-hour iPhone test checklist

Use a lavalier mic if available, phone plugged in, Safari, auto-lock at its default.
Record each case, then fill in the table from the page and `gaps.json`.

| #   | Scenario            | How                                                | Audio lost (s) | Capture gaps | Recovered after? | Notes           |
| --- | ------------------- | -------------------------------------------------- | -------------- | ------------ | ---------------- | --------------- |
| 1   | Screen on, 2 h      | Leave the page in front for 2 h                    |                |              |                  | battery %, heat |
| 2   | Screen locked       | Press the side button for 1 min, unlock            |                |              |                  |                 |
| 3   | App switch          | Open Messages for 1 min, come back                 |                |              |                  |                 |
| 4   | Incoming call       | Call the phone, talk 30 s, hang up                 |                |              |                  |                 |
| 5   | Control Center      | Swipe down, wait 10 s, dismiss                     |                |              |                  |                 |
| 6   | Notification banner | Receive a message while recording                  |                |              |                  |                 |
| 7   | Wi-Fi → 4G          | Turn Wi-Fi off mid-recording, on again after 2 min |                |              |                  |                 |
| 8   | Airplane mode 5 min | Buffering only, then reconnect                     |                |              |                  |                 |
| 9   | Page reload         | Pull to refresh mid-recording, then Upload         |                |              |                  |                 |
| 10  | Home-screen web app | Share → Add to Home Screen, repeat 1–5             |                |              |                  |                 |
| 11  | Low battery mode    | Enable, repeat 1                                   |                |              |                  |                 |

Record the iOS version and iPhone model. Pass bar for "web recording is OK": cases 1, 5,
6, 7, 8, 9 lose 0 s, and cases 2–4 are detected and reported, not silent.

## Tests

```powershell
uv run pytest        # server: frames, gaps, WAV, reconnect, restart
pnpm --filter @lecture-assistant/recorder-spike test   # page: framing, buffer, worklet, gaps
```
