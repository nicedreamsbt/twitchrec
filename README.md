# 🧠 Twitch Auto Recorder

A lightweight, real-time Twitch recording daemon that automatically records specified streamers as soon as they go live, using Twitch **EventSub (WebSocket)** for instant notifications and `streamlink` for recording.

## ✨ Features

- **Real-time Detection**: Uses Twitch API polling (30s default) to detect when streamers go live
- **EventSub WebSocket Support**: Optional user token for instant EventSub WebSocket notifications
- **Duplicate Protection**: Prevents multiple recordings of the same streamer
- **Auto Reconnect**: Automatically reconnects on connection loss
- **Recording Management**: Tracks active recordings and handles cleanup
- **Auto-Remux**: Automatically converts TS → MP4 after recording ends (stream copy, no re-encoding)
- **Custom Hooks**: Optional post-processing commands with placeholders
- **Configurable**: Per-streamer quality and directory settings

## 🚀 Quick Start

### Prerequisites

1. **Python 3.8+**
2. **Twitch API Credentials** (Client ID and Secret)
3. **System Dependencies**:
   - `streamlink` - for recording streams
   - `ffmpeg` - for remuxing video files

### Installation

1. **Clone the repository**:
   ```bash
   git clone <repository-url>
   cd twitchrec
   ```

2. **Install Python dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Install system dependencies**:
   
   **Ubuntu/Debian**:
   ```bash
   sudo apt update
   sudo apt install streamlink ffmpeg
   ```
   
   **macOS**:
   ```bash
   brew install streamlink ffmpeg
   ```
   
   **Windows**:
   - Download from [streamlink.github.io](https://streamlink.github.io/)
   - Download from [ffmpeg.org](https://ffmpeg.org/)

4. **Create virtual environment** (recommended):
   ```bash
   python3 -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

5. **Configure Twitch API**:
   ```bash
   cp .env.example .env
   # Edit .env with your Twitch API credentials
   ```
   
   Get your credentials from: https://dev.twitch.tv/console/apps

6. **Configure streamers**:
   Edit `config.yaml` to add your desired streamers (replace the example ones).

7. **Run the recorder**:
   ```bash
   python twitch_autorec_ws.py
   ```

## 🧠 How It Works

The recorder uses two methods to detect when streamers go live:

### Polling Mode (Default)
- Uses Twitch Helix API to check stream status every 30 seconds (configurable)
- Works with just `TWITCH_CLIENT_ID` and `TWITCH_CLIENT_SECRET` (app access token)
- No additional setup required
- Detects streams within ~30 seconds of going live

### EventSub WebSocket Mode (Optional)
- Instant detection when streamers go live
- Requires `TWITCH_USER_ACCESS_TOKEN` in addition to client credentials
- To get a user token:
  1. Install Twitch CLI: `brew install twitchdev/twitch/twitch-cli` or visit https://github.com/twitchdev/twitch-cli
  2. Run: `twitch token -u` and follow the OAuth flow
  3. Add `TWITCH_USER_ACCESS_TOKEN=your_token` to `.env`

When a streamer goes live:
1. Recorder detects the live stream (polling or EventSub)
2. Starts `streamlink` subprocess to record the stream
3. Monitors the recording process
4. When recording ends, automatically remuxes TS → MP4 using `ffmpeg -c copy` (fast, no re-encoding)
5. Optionally deletes the TS file after successful remux
6. Executes any configured post-hook commands

## 🔧 Configuration

### Environment Variables (.env)

```bash
TWITCH_CLIENT_ID=your_client_id_here
TWITCH_CLIENT_SECRET=your_client_secret_here
```

### Streamer Configuration (config.yaml)

```yaml
record:
  dir: "recordings"           # Base recording directory
  quality: "best"             # Default quality
  retry_open: 5               # Retry attempts
  retry_streams: 3
  poll_interval_seconds: 30   # Polling interval (when not using EventSub)
  remux_mp4: true             # Convert TS to MP4
  cleanup_ts: true            # Delete TS after remux
  post_hook: ""               # Global post-hook command

streams:
  - login: "asmongold"        # Streamer login name
    quality: "720p"           # Recording quality
    dir: "recordings/asmongold"  # Output directory
    remux_mp4: true
    cleanup_ts: true
    post_hook: "rclone move '{out}' gdrive:vods/{login}/"  # Optional post-hook
```

### Post-Hook Placeholders

- `{in}` - Input file path (TS file)
- `{out}` - Output file path (MP4 file)
- `{login}` - Streamer login name
- `{title}` - Stream title
- `{ended_at}` - Recording end timestamp

## 🎯 Usage

### Basic Usage

```bash
# Run in foreground
python twitch_autorec_ws.py

# Run in background
nohup python twitch_autorec_ws.py > log.txt 2>&1 &

# Run with custom config
CONFIG_FILE=my_config.yaml python twitch_autorec_ws.py
```

### Systemd Service (Linux)

Create `/etc/systemd/system/twitch-recorder.service`:

```ini
[Unit]
Description=Twitch Auto Recorder
After=network.target

[Service]
Type=simple
User=your_username
WorkingDirectory=/path/to/twitchrec
ExecStart=/usr/bin/python3 /path/to/twitchrec/twitch_autorec_ws.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Enable and start:
```bash
sudo systemctl enable twitch-recorder
sudo systemctl start twitch-recorder
sudo systemctl status twitch-recorder
```

## 📁 Project Structure

```
twitchrec/
├── twitch_autorec_ws.py    # Main application
├── config.yaml             # Configuration file
├── requirements.txt        # Python dependencies
├── .env.example           # Environment template
├── .gitignore            # Git ignore rules
├── README.md             # This file
└── recordings/           # Recordings directory (created automatically)
```

## 🔍 Monitoring

### Logs

The application logs to both console and `twitch_autorec.log`:

```bash
# View live logs
tail -f twitch_autorec.log

# View recent logs
tail -n 100 twitch_autorec.log
```

### Recording Status

The application tracks active recordings and prevents duplicates. Check the logs for recording status:

```
2024-01-15 10:30:15 - INFO - 🎬 asmongold went live: Playing Elden Ring
2024-01-15 10:30:16 - INFO - Starting recording: streamlink https://twitch.tv/asmongold 720p --output recordings/asmongold/asmongold_20240115_103015.ts
2024-01-15 10:30:17 - INFO - Recording started for asmongold (PID: 12345)
```

## 🛠️ Troubleshooting

### Common Issues

1. **"Failed to authenticate with Twitch"**
   - Check your `TWITCH_CLIENT_ID` and `TWITCH_CLIENT_SECRET`
   - Ensure your Twitch app has the correct permissions

2. **"Could not find user ID for [streamer]"**
   - Verify the streamer login name is correct
   - Check if the streamer exists and is active

3. **"Recording failed"**
   - Ensure `streamlink` is installed and accessible
   - Check if the stream is actually live
   - Verify output directory permissions

4. **"Remux failed"**
   - Ensure `ffmpeg` is installed and accessible
   - Check if the TS file is valid and complete

### Debug Mode

Enable debug logging by setting the log level:

```bash
LOG_LEVEL=DEBUG python twitch_autorec_ws.py
```

## 🔮 Future Improvements

- [ ] Add `stream.offline` detection for cleanup
- [ ] Support auto-renewal of EventSub subscriptions
- [ ] Add filename templating with metadata
- [ ] Discord webhook notifications
- [ ] Docker containerization
- [ ] Web dashboard for monitoring
- [ ] Multiple quality recording
- [ ] Stream health monitoring

## 📄 License

This project is open source. See the LICENSE file for details.

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## ⚠️ Disclaimer

This tool is for personal use only. Please respect Twitch's Terms of Service and the streamers' content policies. Always ensure you have permission to record content before doing so.
