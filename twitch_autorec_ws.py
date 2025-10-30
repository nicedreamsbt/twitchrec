#!/usr/bin/env python3
"""
Twitch Auto Recorder - EventSub WebSocket Implementation
Automatically records Twitch streams when streamers go live.
"""

import asyncio
import json
import logging
import os
import signal
import subprocess
import sys
import time
import websockets
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional, Set
import yaml
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('twitch_autorec.log'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

class TwitchAutoRecorder:
    def __init__(self, config_path: str = "config.yaml"):
        self.config = self.load_config(config_path)
        self.client_id = os.getenv('TWITCH_CLIENT_ID')
        self.client_secret = os.getenv('TWITCH_CLIENT_SECRET')
        self.access_token = None
        self.user_access_token = os.getenv('TWITCH_USER_ACCESS_TOKEN')
        self.websocket = None
        self.session_id = None
        self.active_recordings: Dict[str, subprocess.Popen] = {}
        self.recording_locks: Set[str] = set()
        self.running = True
        self.poll_interval_seconds = int(self.config.get('record', {}).get('poll_interval_seconds', 30))
        
        # Validate configuration
        if not self.client_id or not self.client_secret:
            raise ValueError("TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET must be set")
        
        # Create recordings directory
        os.makedirs(self.config['record']['dir'], exist_ok=True)
        
        # Setup signal handlers
        signal.signal(signal.SIGINT, self.signal_handler)
        signal.signal(signal.SIGTERM, self.signal_handler)

    def load_config(self, config_path: str) -> dict:
        """Load configuration from YAML file."""
        try:
            with open(config_path, 'r') as f:
                return yaml.safe_load(f)
        except FileNotFoundError:
            logger.error(f"Config file {config_path} not found")
            sys.exit(1)
        except yaml.YAMLError as e:
            logger.error(f"Error parsing config file: {e}")
            sys.exit(1)

    def signal_handler(self, signum, frame):
        """Handle shutdown signals gracefully."""
        logger.info(f"Received signal {signum}, shutting down...")
        self.running = False
        self.cleanup_recordings()

    async def get_access_token(self) -> str:
        """Get Twitch access token using client credentials with required scopes."""
        import aiohttp
        
        url = "https://id.twitch.tv/oauth2/token"
        data = {
            'client_id': self.client_id,
            'client_secret': self.client_secret,
            'grant_type': 'client_credentials'
        }
        
        async with aiohttp.ClientSession() as session:
            async with session.post(url, data=data) as response:
                if response.status == 200:
                    result = await response.json()
                    return result['access_token']
                else:
                    raise Exception(f"Failed to get access token: {response.status}")

    async def subscribe_to_stream_online(self, user_id: str) -> bool:
        """Subscribe to stream.online events for a specific user."""
        import aiohttp
        
        url = "https://api.twitch.tv/helix/eventsub/subscriptions"
        headers = {
            'Client-ID': self.client_id,
            'Authorization': f'Bearer {self.access_token}',
            'Content-Type': 'application/json'
        }
        
        data = {
            'type': 'stream.online',
            'version': '1',
            'condition': {'broadcaster_user_id': user_id},
            'transport': {
                'method': 'websocket',
                'session_id': self.session_id
            }
        }
        
        async with aiohttp.ClientSession() as session:
            async with session.post(url, headers=headers, json=data) as response:
                if response.status == 202:
                    logger.info(f"Subscribed to stream.online for user {user_id}")
                    return True
                else:
                    body = await response.text()
                    logger.error(f"Failed to subscribe to user {user_id}: {response.status} - {body}")
                    return False

    async def get_user_id(self, login: str) -> Optional[str]:
        """Get user ID from login name."""
        import aiohttp
        
        url = f"https://api.twitch.tv/helix/users?login={login}"
        headers = {
            'Client-ID': self.client_id,
            'Authorization': f'Bearer {self.access_token}'
        }
        
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    if data['data']:
                        return data['data'][0]['id']
                else:
                    body = await response.text()
                    logger.error(f"Failed to fetch user id for {login}: {response.status} - {body}")
                return None

    async def get_user_ids(self, logins: Set[str]) -> Dict[str, str]:
        """Batch resolve user IDs for a set of logins."""
        ids: Dict[str, str] = {}
        for login in logins:
            uid = await self.get_user_id(login)
            if uid:
                ids[login] = uid
        return ids

    async def get_live_user_ids(self, user_ids: Set[str]) -> Set[str]:
        """Return the subset of user_ids that are currently live using Helix /streams."""
        import aiohttp
        live: Set[str] = set()
        if not user_ids:
            return live

        headers = {
            'Client-ID': self.client_id,
            'Authorization': f'Bearer {self.access_token}',
        }

        # Helix streams supports up to 100 user_id per request; our list is small
        params = []
        for uid in user_ids:
            params.append(('user_id', uid))

        url = 'https://api.twitch.tv/helix/streams'
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers, params=params) as response:
                if response.status == 200:
                    data = await response.json()
                    for item in data.get('data', []):
                        live.add(item['user_id'])
                else:
                    body = await response.text()
                    logger.error(f"Failed to fetch streams: {response.status} - {body}")
        return live

    async def handle_message(self, message: dict):
        """Handle incoming WebSocket messages."""
        message_type = message.get('metadata', {}).get('message_type')
        
        if message_type == 'session_welcome':
            self.session_id = message['payload']['session']['id']
            logger.info(f"Connected to EventSub with session ID: {self.session_id}")
            
            # Subscribe to all configured streamers
            for stream in self.config['streams']:
                user_id = await self.get_user_id(stream['login'])
                if user_id:
                    await self.subscribe_to_stream_online(user_id)
                else:
                    logger.error(f"Could not find user ID for {stream['login']}")
        
        elif message_type == 'notification':
            event = message['payload']['event']
            if event['type'] == 'stream.online':
                await self.handle_stream_online(event)
        
        elif message_type == 'session_keepalive':
            logger.debug("Received keepalive")
        
        elif message_type == 'session_reconnect':
            logger.info("Session reconnect requested")
            # In a real implementation, you'd reconnect here
        
        elif message_type == 'revocation':
            logger.warning(f"Subscription revoked: {message['payload']['subscription']}")

    async def handle_stream_online(self, event: dict):
        """Handle stream.online notification."""
        broadcaster_login = event['broadcaster_user_login']
        stream_title = event.get('title', 'Unknown')
        started_at = event['started_at']
        
        logger.info(f"🎬 {broadcaster_login} went live: {stream_title}")
        
        # Find stream configuration
        stream_config = None
        for stream in self.config['streams']:
            if stream['login'].lower() == broadcaster_login.lower():
                stream_config = stream
                break
        
        if not stream_config:
            logger.warning(f"No configuration found for {broadcaster_login}")
            return
        
        # Check if already recording
        if broadcaster_login in self.recording_locks:
            logger.info(f"Already recording {broadcaster_login}, skipping")
            return
        
        # Start recording
        await self.start_recording(broadcaster_login, stream_config, stream_title, started_at)

    async def start_recording(self, login: str, config: dict, title: str, started_at: str):
        """Start recording a stream."""
        self.recording_locks.add(login)
        
        # Prepare output directory
        output_dir = config.get('dir', self.config['record']['dir'])
        os.makedirs(output_dir, exist_ok=True)
        
        # Generate filename
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{login}_{timestamp}.ts"
        output_path = os.path.join(output_dir, filename)
        
        # Build streamlink command
        quality = config.get('quality', self.config['record']['quality'])
        retry_open = self.config['record']['retry_open']
        retry_streams = self.config['record']['retry_streams']
        
        cmd = [
            'streamlink',
            f'https://twitch.tv/{login}',
            quality,
            '--output', output_path,
            '--retry-open', str(retry_open),
            '--retry-streams', str(retry_streams),
            '--force'
        ]
        
        logger.info(f"Starting recording: {' '.join(cmd)}")
        
        try:
            # Start streamlink process
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            
            self.active_recordings[login] = process
            logger.info(f"Recording started for {login} (PID: {process.pid})")
            
            # Monitor process in background
            asyncio.create_task(self.monitor_recording(login, process, output_path, config, title, started_at))
            
        except Exception as e:
            logger.error(f"Failed to start recording for {login}: {e}")
            self.recording_locks.discard(login)

    async def monitor_recording(self, login: str, process: subprocess.Popen, output_path: str, config: dict, title: str, started_at: str):
        """Monitor a recording process and handle completion."""
        try:
            # Wait for process to complete
            return_code = process.wait()
            
            logger.info(f"Recording finished for {login} (exit code: {return_code})")
            
            # Post-process if successful or interrupted by SIGINT (130)
            if return_code in (0, 130) and os.path.exists(output_path):
                await self.post_process_recording(login, output_path, config, title, started_at)
            else:
                logger.error(f"Recording failed for {login}")
            
        except Exception as e:
            logger.error(f"Error monitoring recording for {login}: {e}")
        finally:
            # Cleanup
            self.active_recordings.pop(login, None)
            self.recording_locks.discard(login)

    async def post_process_recording(self, login: str, output_path: str, config: dict, title: str, started_at: str):
        """Post-process a completed recording."""
        logger.info(f"Post-processing recording for {login}")
        
        # Remux to MP4 if enabled
        if config.get('remux_mp4', self.config['record']['remux_mp4']):
            mp4_path = output_path.replace('.ts', '.mp4')
            await self.remux_to_mp4(output_path, mp4_path)
            
            # Cleanup TS file if enabled
            if config.get('cleanup_ts', self.config['record']['cleanup_ts']):
                try:
                    os.remove(output_path)
                    logger.info(f"Cleaned up TS file: {output_path}")
                except Exception as e:
                    logger.error(f"Failed to cleanup TS file: {e}")
            
            output_path = mp4_path
        
        # Execute post-hook command
        post_hook = config.get('post_hook', self.config['record'].get('post_hook', ''))
        if post_hook:
            await self.execute_post_hook(post_hook, output_path, login, title, started_at)

    async def remux_to_mp4(self, input_path: str, output_path: str):
        """Remux TS file to MP4 using ffmpeg."""
        cmd = [
            'ffmpeg',
            '-i', input_path,
            '-c', 'copy',
            '-y',  # Overwrite output file
            '-loglevel', 'error',  # Suppress verbose output for speed
            output_path
        ]
        
        logger.info(f"Remuxing: {' '.join(cmd)}")
        
        try:
            # Use synchronous subprocess.run in a thread so it completes even if event loop shuts down
            def run_remux():
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=300  # 5 minute timeout
                )
                return result
            
            result = await asyncio.to_thread(run_remux)
            
            if result.returncode == 0:
                logger.info(f"Successfully remuxed to: {output_path}")
            else:
                err = result.stderr or result.stdout
                logger.error(f"Remux failed (code {result.returncode}): {err[:500]}")
                
        except subprocess.TimeoutExpired:
            logger.error(f"Remux timed out after 5 minutes")
        except Exception as e:
            logger.error(f"Error during remux: {e}")

    async def execute_post_hook(self, command: str, output_path: str, login: str, title: str, started_at: str):
        """Execute post-hook command with placeholders."""
        # Replace placeholders
        command = command.replace('{in}', output_path)
        command = command.replace('{out}', output_path)
        command = command.replace('{login}', login)
        command = command.replace('{title}', title)
        command = command.replace('{ended_at}', datetime.now().isoformat())
        
        logger.info(f"Executing post-hook: {command}")
        
        try:
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            stdout, stderr = await process.communicate()
            
            if process.returncode == 0:
                logger.info(f"Post-hook completed successfully")
            else:
                logger.error(f"Post-hook failed: {stderr.decode()}")
                
        except Exception as e:
            logger.error(f"Error executing post-hook: {e}")

    def cleanup_recordings(self):
        """Clean up active recordings on shutdown."""
        logger.info("Cleaning up active recordings...")
        for login, process in self.active_recordings.items():
            if process.poll() is None:  # Process is still running
                logger.info(f"Terminating recording for {login}")
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    logger.warning(f"Force killing recording for {login}")
                    process.kill()

    async def run(self):
        """Main event loop."""
        logger.info("Starting Twitch Auto Recorder...")
        
        # Get access token
        try:
            if self.user_access_token:
                self.access_token = self.user_access_token
                logger.info("Using provided user access token")
            else:
                self.access_token = await self.get_access_token()
                logger.info("Successfully authenticated with Twitch (app access token)")
        except Exception as e:
            logger.error(f"Failed to authenticate: {e}")
            return

        # If we have a user token, use EventSub WS. Otherwise, use polling fallback with app token.
        using_eventsub = bool(self.user_access_token)

        if using_eventsub:
            # Connect to EventSub WebSocket
            uri = "wss://eventsub.wss.twitch.tv/ws"
            while self.running:
                try:
                    logger.info(f"Connecting to {uri}")
                    async with websockets.connect(uri) as websocket:
                        self.websocket = websocket
                        logger.info("Connected to Twitch EventSub")
                        
                        async for message in websocket:
                            if not self.running:
                                break
                            
                            try:
                                data = json.loads(message)
                                await self.handle_message(data)
                            except json.JSONDecodeError as e:
                                logger.error(f"Failed to parse message: {e}")
                            except Exception as e:
                                logger.error(f"Error handling message: {e}")
                                
                except websockets.exceptions.ConnectionClosed:
                    logger.warning("WebSocket connection closed, reconnecting in 5 seconds...")
                    await asyncio.sleep(5)
                except Exception as e:
                    logger.error(f"WebSocket error: {e}")
                    await asyncio.sleep(5)
        else:
            # Polling fallback
            logger.info(f"No user token provided; using polling fallback every {self.poll_interval_seconds}s")
            # Resolve user IDs once
            login_set: Set[str] = set(s['login'] for s in self.config.get('streams', []))
            login_to_id = await self.get_user_ids(login_set)
            id_to_login = {v: k for k, v in login_to_id.items()}
            if not login_to_id:
                logger.error("Could not resolve any user IDs from configured logins")
                return

            while self.running:
                try:
                    live_ids = await self.get_live_user_ids(set(login_to_id.values()))
                    # For each live login, start recording if not already
                    for live_uid in live_ids:
                        login = id_to_login.get(live_uid)
                        if not login:
                            continue
                        # Fake minimal event payload values used by start_recording
                        stream_title = 'Live'
                        started_at = datetime.now(timezone.utc).isoformat()

                        # Ensure config lookup and duplicate protection
                        stream_config = next((s for s in self.config['streams'] if s['login'].lower() == login.lower()), None)
                        if stream_config and login not in self.recording_locks:
                            await self.start_recording(login, stream_config, stream_title, started_at)
                except Exception as e:
                    logger.error(f"Polling error: {e}")
                await asyncio.sleep(self.poll_interval_seconds)
        
        logger.info("Twitch Auto Recorder stopped")

async def main():
    """Main entry point."""
    try:
        recorder = TwitchAutoRecorder()
        await recorder.run()
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())
