Here’s a concise design document you can drop right into **Cursor** as a planning note for this project:

---

# 🧠 Twitch Auto Recorder – Design Document

## 🎯 Goal

Create a lightweight, real-time Twitch recording daemon that automatically records specified streamers as soon as they go live, using Twitch **EventSub (WebSocket)** for instant notifications and `streamlink` for recording.

---

## 🧩 System Overview

### Architecture

```
┌────────────────────────┐
│ Twitch EventSub Server │
└────────────┬───────────┘
             │ WebSocket
┌────────────▼────────────┐
│ twitch_autorec_ws.py    │
│  • Connects to EventSub │
│  • Subscribes to stream.online│
│  • Launches Streamlink  │
│  • Monitors exit + hooks│
└────────────┬────────────┘
             │ Subprocess
┌────────────▼────────────┐
│ Streamlink CLI          │
│  • Records live stream  │
│  • Outputs .ts files    │
└────────────┬────────────┘
             │ Postprocess
┌────────────▼────────────┐
│ ffmpeg (Remux → .mp4)   │
│ Optional post-hook cmd  │
└─────────────────────────┘
```

---

## ⚙️ Components

### 1. **Event Listener**

* Connects to `wss://eventsub.wss.twitch.tv/ws`
* On `session_welcome`, subscribes via REST API to:

  * `stream.online` for each configured streamer
* On notification → launches a Streamlink recording.

### 2. **Recorder Manager**

* Starts `streamlink` as a subprocess.
* Prevents duplicate recordings per streamer.
* Monitors process exit; runs post-processing when done.

### 3. **Post-Processing Hook**

* Optionally **remuxes** `.ts` → `.mp4` using ffmpeg (`-c copy`).
* Optional cleanup of `.ts` after success.
* Executes a configurable **post-hook command** (e.g., upload, notify).

---

## 🧾 Configuration

### `config.yaml`

```yaml
record:
  dir: "recordings"
  quality: "best"
  retry_open: 5
  retry_streams: 3
  remux_mp4: true
  cleanup_ts: true
  post_hook: ""   # global command

streams:
  - login: "asmongold"
    quality: "720p"
    dir: "records/asmongold"
    post_hook: "rclone move '{out}' gdrive:vods/{login}/"
  - login: "pokimane"
    quality: "1080p"
    remux_mp4: true
```

### Env Vars

```
TWITCH_CLIENT_ID
TWITCH_CLIENT_SECRET
```

---

## 🧠 Key Behaviors

| Feature                  | Description                                                                       |
| ------------------------ | --------------------------------------------------------------------------------- |
| **Instant Detection**    | Uses EventSub WebSocket (no polling).                                             |
| **Duplicate Protection** | Lock per-streamer process.                                                        |
| **Auto Reconnect**       | Rejoins on EventSub reconnect / connection loss.                                  |
| **Recording Management** | Track active recordings in memory; restart if stopped.                            |
| **Auto-Remux**           | Convert TS → MP4 after recording ends.                                            |
| **Custom Hooks**         | Optional post-command with placeholders `{in}`, `{out}`, `{login}`, `{ended_at}`. |

---

## 🚀 Run Instructions

```bash
export TWITCH_CLIENT_ID="your_id"
export TWITCH_CLIENT_SECRET="your_secret"
python twitch_autorec_ws.py
```

or

```bash
nohup python twitch_autorec_ws.py > log.txt 2>&1 &
```

---

## 🔮 Future Improvements

* Add **stream.offline** detection to trigger cleanup or summaries.
* Support **auto-renewal** of EventSub subscriptions every 9–10 days.
* Add **filename templating** (`{date}_{title}`) using Streamlink metadata.
* Optional **Discord webhook** for live/offline notifications.
* Docker containerization for easy deployment.

---

Would you like me to format this as a **Markdown design file (`DESIGN.md`)** you can paste directly into your repo?
