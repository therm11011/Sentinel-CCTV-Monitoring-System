# Sentinel CCTV Dashboard Boilerplate

A multi-service CCTV operations starter with a Laravel 13 core API, FastAPI stream/analysis gateway, Vue 3 operator wall, React incident console, and Tailwind CSS 4.

## Architecture

- `apps/core-api` — Laravel REST API, intended for auth, cameras, incidents, permissions, and audit logs.
- `apps/stream-service` — FastAPI boundary for signed HLS/WebRTC URLs and future OpenCV/AI jobs.
- `apps/vue-operator` — live camera grid for security operators (`:5173`).
- `apps/react-admin` — incident/admin console (`:5174`).

The demo uses mock API data and a public HLS URL. Never expose RTSP credentials to either browser. In production, ingest RTSP server-side and issue short-lived HLS/WebRTC playback URLs.

## Run locally

Prerequisites: PHP 8.3+, Composer, Node 20+, Python 3.11+ and PostgreSQL (for persistence).

### go2rtc camera gateway

The Windows go2rtc binary is installed under `infra/go2rtc/bin` and its private camera configuration is `infra/go2rtc/go2rtc.local.yaml`. The local configuration is ignored by Git.

Start the gateway from the repository root:

```powershell
npm.cmd run dev:go2rtc
```

Open `http://127.0.0.1:1984` to inspect streams. Camera 1 is available to the dashboard at `http://127.0.0.1:1984/api/stream.m3u8?src=cam01&mp4`. Add cameras by copying `cam01` inside the private YAML and changing its name and RTSP URL. A safe template is available at `infra/go2rtc/go2rtc.yaml.example`.

The API and relayed RTSP listener bind only to localhost. WebRTC uses TCP/UDP port `8555`; permit that port in Windows Firewall only if other trusted LAN devices need playback.

### Storage-safe 24/7 recording

The stream service records from go2rtc on the server; it never writes to a camera's internal SD card. Install FFmpeg and ensure `ffmpeg` is available on `PATH`. For production, set `SENTINEL_RECORDING_ROOT` to a dedicated surveillance drive or mounted network volume before starting FastAPI:

```powershell
$env:SENTINEL_RECORDING_ROOT = 'D:\SentinelRecordings'
.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir apps/stream-service --port 8100
```

The dashboard offers three profiles: Native preserves the source without transcoding, Efficient uses HEVC, and Compact stores 720p HEVC. Footage is split into 15-minute MP4 files. Retention days and a per-camera storage cap are enforced by deleting the oldest segments first. The selected profile only applies to recordings started afterward.

### ONVIF camera movement

ONVIF credentials stay in the FastAPI stream service and are never returned to the browser. Configure only cameras that support ONVIF, using the same IDs shown by the dashboard:

```powershell
$env:SENTINEL_ONVIF_CAMERAS = '[{"camera_id":"cam-02","host":"192.168.1.51","port":2020,"username":"operator","password":"replace-me","scheme":"http","verify_tls":true}]'
npm.cmd run dev:stream
```

Add one array item per physical camera. Enable ONVIF and create a restricted operator account on each camera first. The dashboard probes all configured devices concurrently and shows press-and-hold pan, tilt, and zoom controls only when a device advertises PTZ. Releasing or leaving a control sends an explicit stop command. Audio-backchannel capability is also detected for the planned push-to-talk feature, but PTZ support does not by itself guarantee two-way audio.

The dashboard's Event Stream uses a server-sent-events connection to FastAPI. FastAPI creates an ONVIF PullPoint subscription for each configured camera, polls them concurrently, and forwards normalized motion, tamper, alarm, and device-state notifications. The browser reconnects the event stream automatically if the connection drops. Available event topics depend on the camera model and its detection settings; enable motion or person detection in the camera before testing.

### Tapo hardware privacy mode

Tapo hardware privacy mode uses the camera's encrypted local Tapo protocol through `python-kasa`; it is separate from ONVIF. Configure the TP-Link/Tapo account email and password that owns each device. Do not use the ONVIF Camera Account credentials:

```powershell
$env:SENTINEL_TAPO_CAMERAS = '[{"camera_id":"cam-02","host":"192.168.1.98","username":"owner@example.com","password":"replace-me"},{"camera_id":"cam-03","host":"192.168.1.99","username":"owner@example.com","password":"replace-me"}]'
npm.cmd run dev:stream
```

The dashboard shows a Privacy button only after the Tapo connection succeeds. Enabling it asks for confirmation, activates the camera's lens mask, stops Sentinel recording, hides playback, and disables PTZ. Privacy status is checked once when the dashboard opens rather than continuously because repeated failed authentication can temporarily block local Tapo access. Some camera firmware requires enabling **Tapo Lab > Third-Party Compatibility** in the Tapo app. Credentials remain server-side, but this integration uses an unofficial community library and can be affected by camera firmware updates.

```bash
# terminal 1
cd apps/core-api
php artisan serve

# terminal 2
python -m venv .venv
.venv/Scripts/pip install -r apps/stream-service/requirements.txt
npm.cmd run dev:stream

# terminal 3 (from repository root)
npm install
npm run dev:vue

# optional terminal 4
npm run dev:react
```

Laravel is preconfigured with its generated `.env`. Update `DB_*` values for PostgreSQL before adding persistence. API routes live under `/api/v1`; FastAPI docs are at `http://localhost:8100/docs`.

## Production checklist

- Add Laravel Sanctum/OIDC, RBAC, audit trails, rate limiting, and encrypted camera secrets.
- Use go2rtc or a managed media server for RTSP-to-WebRTC/HLS ingest.
- Put stream signing and authorization behind Laravel; keep cameras on a private VLAN.
- Add queues/Redis for detection jobs and WebSockets/SSE for live alerts.
- Define retention, privacy masking, evidence export, and regional compliance policies.
