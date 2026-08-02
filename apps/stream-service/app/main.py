import asyncio
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import subprocess
from threading import Lock
from time import time_ns
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.onvif import OnvifError, create_event_subscription, discover as discover_onvif, load_devices, move as move_onvif, pull_events, stop as stop_onvif
from app.tapo import TapoError, load_tapo_devices, privacy_status, set_privacy

app = FastAPI(title="Sentinel Stream Service", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://localhost:5174"], allow_methods=["*"], allow_headers=["*"])


class AnalyzeRequest(BaseModel):
    camera_id: str
    features: list[str] = ["motion", "person"]


class RecordingRequest(BaseModel):
    profile: str = "efficient"
    retention_days: int = 7
    max_storage_gb: int = 50


class PtzMoveRequest(BaseModel):
    pan: float = Field(default=0, ge=-1, le=1)
    tilt: float = Field(default=0, ge=-1, le=1)
    zoom: float = Field(default=0, ge=-1, le=1)


class PrivacyRequest(BaseModel):
    enabled: bool


RECORDING_ROOT = Path(
    os.getenv(
        "SENTINEL_RECORDING_ROOT",
        Path(__file__).resolve().parents[3] / "storage" / "recordings",
    )
).resolve()
GO2RTC_RTSP = os.getenv("GO2RTC_RTSP", "rtsp://127.0.0.1:8554")
CAMERAS = {f"cam-{index:02d}": f"cam{index:02d}" for index in range(1, 10)}
PROFILES = {
    "native": {
        "label": "Native quality",
        "description": "Original camera bitrate; lowest server CPU usage.",
        "args": ["-c", "copy"],
    },
    "efficient": {
        "label": "Efficient HEVC",
        "description": "HEVC compression for a strong quality/storage balance.",
        "args": ["-c:v", "libx265", "-preset", "veryfast", "-crf", "30", "-an"],
    },
    "compact": {
        "label": "Compact 720p",
        "description": "720p HEVC for maximum retention on limited storage.",
        "args": [
            "-vf", "scale=-2:720", "-c:v", "libx265", "-preset", "veryfast",
            "-crf", "34", "-an",
        ],
    },
}
recorders: dict[str, dict] = {}
recorder_lock = Lock()
event_subscribers: set[asyncio.Queue] = set()
event_tasks: dict[str, asyncio.Task] = {}


def onvif_device(camera_id: str):
    if camera_id not in CAMERAS:
        raise HTTPException(404, "Camera not found")
    device = load_devices().get(camera_id)
    if not device:
        raise HTTPException(404, "ONVIF is not configured for this camera")
    return device


def tapo_device(camera_id: str):
    if camera_id not in CAMERAS:
        raise HTTPException(404, "Camera not found")
    device = load_tapo_devices().get(camera_id)
    if not device:
        raise HTTPException(404, "Tapo hardware control is not configured for this camera")
    return device


def normalize_event(camera_id: str, event: dict) -> dict:
    topic = event["topic"].split(":")[-1]
    short_topic = topic.split("/")[-2:] if "/" in topic else [topic]
    label = " ".join(short_topic).replace("_", " ")
    values = {key.lower(): value for key, value in event["properties"].items()}
    active = any(str(value).lower() in {"true", "1", "active", "on"} for value in values.values())
    lowered = topic.lower()
    severity = "high" if any(word in lowered for word in ("tamper", "intrusion", "alarm")) else "medium"
    return {
        "id": f"ONVIF-{camera_id}-{time_ns()}",
        "camera_id": camera_id,
        "type": label or "Device event",
        "topic": event["topic"],
        "severity": severity if active else "low",
        "active": active,
        "occurred_at": event.get("occurred_at") or datetime.now(UTC).isoformat(),
        "properties": event["properties"],
    }


async def publish_event(event: dict):
    for queue in tuple(event_subscribers):
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        queue.put_nowait(event)


async def poll_onvif_events(camera_id: str, device):
    while True:
        try:
            subscription_url = await create_event_subscription(device)
            while True:
                for event in await pull_events(device, subscription_url):
                    await publish_event(normalize_event(camera_id, event))
        except asyncio.CancelledError:
            raise
        except OnvifError:
            await asyncio.sleep(5)


def ensure_event_tasks():
    for camera_id, device in load_devices().items():
        task = event_tasks.get(camera_id)
        if camera_id in CAMERAS and (not task or task.done()):
            event_tasks[camera_id] = asyncio.create_task(poll_onvif_events(camera_id, device))


def find_ffmpeg() -> str | None:
    configured = os.getenv("FFMPEG_PATH")
    if configured and Path(configured).is_file():
        return configured
    discovered = shutil.which("ffmpeg")
    if discovered:
        return discovered
    winget_root = Path(os.getenv("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    return next(
        (str(path) for path in winget_root.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe")),
        None,
    )


def camera_directory(camera_id: str) -> Path:
    if camera_id not in CAMERAS:
        raise HTTPException(404, "Camera not found")
    return RECORDING_ROOT / camera_id


def directory_size(path: Path) -> int:
    return sum(file.stat().st_size for file in path.glob("*.mp4") if file.is_file())


def prune_recordings(camera_id: str, retention_days: int, max_storage_gb: int):
    path = camera_directory(camera_id)
    if not path.exists():
        return
    files = sorted((file for file in path.glob("*.mp4") if file.is_file()), key=lambda file: file.stat().st_mtime)
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    for file in list(files):
        modified = datetime.fromtimestamp(file.stat().st_mtime, UTC)
        if modified < cutoff:
            file.unlink(missing_ok=True)
            files.remove(file)

    limit = max_storage_gb * 1024**3
    total = sum(file.stat().st_size for file in files)
    while files and total > limit:
        oldest = files.pop(0)
        total -= oldest.stat().st_size
        oldest.unlink(missing_ok=True)


def recording_status(camera_id: str) -> dict:
    entry = recorders.get(camera_id)
    active = bool(entry and entry["process"].poll() is None)
    if entry and not active:
        recorders.pop(camera_id, None)
    path = camera_directory(camera_id)
    return {
        "camera_id": camera_id,
        "recording": active,
        "profile": entry["profile"] if active else None,
        "retention_days": entry["retention_days"] if active else None,
        "max_storage_gb": entry["max_storage_gb"] if active else None,
        "used_bytes": directory_size(path) if path.exists() else 0,
        "storage_path": str(path),
    }


@app.get("/recording-profiles")
def recording_profiles():
    return {"profiles": PROFILES, "recording_root": str(RECORDING_ROOT)}


@app.get("/recordings")
def recordings():
    for camera_id, entry in list(recorders.items()):
        prune_recordings(camera_id, entry["retention_days"], entry["max_storage_gb"])
    return {camera_id: recording_status(camera_id) for camera_id in CAMERAS}


@app.post("/recordings/{camera_id}/start", status_code=202)
def start_recording(camera_id: str, payload: RecordingRequest):
    camera_directory(camera_id)
    if payload.profile not in PROFILES:
        raise HTTPException(422, "Unknown recording profile")
    if not 1 <= payload.retention_days <= 365:
        raise HTTPException(422, "Retention must be between 1 and 365 days")
    if not 1 <= payload.max_storage_gb <= 10000:
        raise HTTPException(422, "Storage limit must be between 1 and 10000 GB")
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise HTTPException(503, "FFmpeg is required for server-side recording")

    with recorder_lock:
        if recording_status(camera_id)["recording"]:
            return recording_status(camera_id)
        prune_recordings(camera_id, payload.retention_days, payload.max_storage_gb)
        output_dir = camera_directory(camera_id)
        output_dir.mkdir(parents=True, exist_ok=True)
        output = output_dir / "%Y-%m-%d_%H-%M-%S.mp4"
        stream_name = CAMERAS[camera_id]
        command = [
            ffmpeg, "-hide_banner", "-loglevel", "warning", "-rtsp_transport", "tcp",
            "-i", f"{GO2RTC_RTSP}/{stream_name}", *PROFILES[payload.profile]["args"],
            "-f", "segment", "-segment_time", "900", "-reset_timestamps", "1",
            "-segment_format_options",
            "movflags=+frag_keyframe+empty_moov+default_base_moof",
            "-strftime", "1", str(output),
        ]
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        recorders[camera_id] = {
            "process": process,
            "profile": payload.profile,
            "retention_days": payload.retention_days,
            "max_storage_gb": payload.max_storage_gb,
        }
        return recording_status(camera_id)


@app.post("/recordings/{camera_id}/stop")
def stop_recording(camera_id: str):
    camera_directory(camera_id)
    with recorder_lock:
        entry = recorders.pop(camera_id, None)
        if entry and entry["process"].poll() is None:
            try:
                entry["process"].stdin.write(b"q\n")
                entry["process"].stdin.flush()
                entry["process"].wait(timeout=10)
            except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
                entry["process"].terminate()
                try:
                    entry["process"].wait(timeout=5)
                except subprocess.TimeoutExpired:
                    entry["process"].kill()
            finally:
                if entry["process"].stdin:
                    entry["process"].stdin.close()
    return recording_status(camera_id)


@app.post("/recordings/prune")
def prune_all_recordings():
    for camera_id, entry in list(recorders.items()):
        prune_recordings(camera_id, entry["retention_days"], entry["max_storage_gb"])
    return {"status": "ok"}


@app.get("/health")
def health():
    return {"status": "ok", "service": "fastapi-stream", "time": datetime.now(UTC)}


@app.get("/onvif/devices")
async def onvif_devices():
    async def probe(camera_id, device):
        try:
            capabilities = await discover_onvif(device)
            status = {key: value for key, value in capabilities.items() if not key.endswith("_url") and key != "profile_token"}
        except OnvifError as error:
            status = {"connected": False, "ptz": False, "audio_backchannel": False, "error": str(error)}
        return camera_id, status

    configured = [item for item in load_devices().items() if item[0] in CAMERAS]
    results = await asyncio.gather(*(probe(camera_id, device) for camera_id, device in configured))
    return dict(results)


@app.get("/onvif/events")
async def onvif_event_stream(request: Request):
    ensure_event_tasks()
    queue = asyncio.Queue(maxsize=100)
    event_subscribers.add(queue)

    async def stream():
        try:
            yield ": connected\n\n"
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"data: {json.dumps(event, separators=(',', ':'))}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            event_subscribers.discard(queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/onvif/{camera_id}/ptz/move", status_code=202)
async def ptz_move(camera_id: str, payload: PtzMoveRequest):
    if payload.pan == payload.tilt == payload.zoom == 0:
        raise HTTPException(422, "At least one movement axis is required")
    try:
        await move_onvif(onvif_device(camera_id), payload.pan, payload.tilt, payload.zoom)
    except OnvifError as error:
        raise HTTPException(502, str(error)) from error
    return {"camera_id": camera_id, "moving": True}


@app.post("/onvif/{camera_id}/ptz/stop")
async def ptz_stop(camera_id: str):
    try:
        await stop_onvif(onvif_device(camera_id))
    except OnvifError as error:
        raise HTTPException(502, str(error)) from error
    return {"camera_id": camera_id, "moving": False}


@app.get("/tapo/devices")
async def tapo_devices():
    async def probe(camera_id, device):
        try:
            enabled = await privacy_status(device)
            status = {"connected": True, "privacy_enabled": enabled}
        except TapoError as error:
            status = {"connected": False, "privacy_enabled": False, "error": str(error)}
        return camera_id, status

    configured = [item for item in load_tapo_devices().items() if item[0] in CAMERAS]
    results = await asyncio.gather(*(probe(camera_id, device) for camera_id, device in configured))
    return dict(results)


@app.put("/tapo/{camera_id}/privacy")
async def update_tapo_privacy(camera_id: str, payload: PrivacyRequest):
    try:
        enabled = await set_privacy(tapo_device(camera_id), payload.enabled)
    except TapoError as error:
        raise HTTPException(502, str(error)) from error
    if enabled:
        await asyncio.to_thread(stop_recording, camera_id)
    return {"camera_id": camera_id, "connected": True, "privacy_enabled": enabled}


@app.get("/streams/{camera_id}")
def stream(camera_id: str):
    if not camera_id.startswith("cam-"):
        raise HTTPException(404, "Camera not found")
    return {"camera_id": camera_id, "protocol": "hls", "playback_url": "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8", "expires_in": 300}


@app.post("/analysis/jobs", status_code=202)
def create_analysis_job(payload: AnalyzeRequest):
    return {"job_id": f"job-{payload.camera_id}", "status": "queued", "features": payload.features}
