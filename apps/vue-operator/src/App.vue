<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Bell,
  Camera,
  Eye,
  EyeOff,
  Grid2X2,
  HardDrive,
  Maximize2,
  Radio,
  Search,
  ShieldCheck,
  TriangleAlert,
  ZoomIn,
  ZoomOut,
} from "lucide-vue-next";
import HlsPlayer from "./components/HlsPlayer.vue";
type Cam = {
  id: string;
  name: string;
  zone: string;
  status: string;
  recording: boolean;
  stream_url: string | null;
  player_url?: string | null;
};
type Incident = {
  id: string;
  camera: string;
  type: string;
  severity: string;
  status: string;
  occurred_at: string;
  active?: boolean;
};
type RecordingStatus = {
  recording: boolean;
  profile: string | null;
  used_bytes: number;
  max_storage_gb: number | null;
};
type OnvifStatus = {
  connected: boolean;
  ptz: boolean;
  audio_backchannel: boolean;
  error?: string;
};
type PrivacyStatus = {
  connected: boolean;
  privacy_enabled: boolean;
  error?: string;
};
const cameras = ref<Cam[]>([]),
  incidents = ref<Incident[]>([]),
  selected = ref("cam-01"),
  query = ref("");
const gridSize = ref<1 | 4 | 9>(4);
const feedStates = ref<Record<string, "connecting" | "live" | "offline">>({});
const recordingStates = ref<Record<string, RecordingStatus>>({});
const recordingBusy = ref<Record<string, boolean>>({});
const recordingError = ref("");
const onvifStates = ref<Record<string, OnvifStatus>>({});
const ptzError = ref("");
const movingCamera = ref<string | null>(null);
const liveEvents = ref<Incident[]>([]);
const eventStreamConnected = ref(false);
const privacyStates = ref<Record<string, PrivacyStatus>>({});
const privacyBusy = ref<Record<string, boolean>>({});
const privacyError = ref("");
const recordingProfile = ref("efficient");
const retentionDays = ref(7);
const maxStorageGb = ref(50);
let recordingPoll: ReturnType<typeof setInterval> | null = null;
let eventSource: EventSource | null = null;
const visible = computed(() =>
  cameras.value.filter((c) =>
    (c.name + c.zone).toLowerCase().includes(query.value.toLowerCase()),
  ),
);
const gridCameras = computed(() => {
  if (gridSize.value === 1) {
    const active = visible.value.find((camera) => camera.id === selected.value);
    return active ? [active] : visible.value.slice(0, 1);
  }

  return visible.value.slice(0, gridSize.value);
});
const onlineCount = computed(
  () => cameras.value.filter((camera) => camera.status !== "offline").length,
);
const healthPercent = computed(() =>
  cameras.value.length
    ? Math.round((onlineCount.value / cameras.value.length) * 100)
    : 0,
);
const eventItems = computed(() => [...liveEvents.value, ...incidents.value].slice(0, 20));
const activeEventCount = computed(() => liveEvents.value.filter((event) => event.active).length);

function selectGridSize(size: 1 | 4 | 9) {
  gridSize.value = size;
  if (size === 1 && !visible.value.some((camera) => camera.id === selected.value)) {
    selected.value = visible.value[0]?.id ?? "";
  }
}

async function enterFullscreen(cameraId: string) {
  selected.value = cameraId;
  const tile = document.getElementById(`camera-${cameraId}`);
  if (tile?.requestFullscreen) await tile.requestFullscreen();
}

function displayStatus(camera: Cam) {
  if (privacyStates.value[camera.id]?.privacy_enabled) return "PRIVACY";
  if (camera.status === "offline" || feedStates.value[camera.id] === "offline") {
    return "OFFLINE";
  }
  return feedStates.value[camera.id] === "live" ? "LIVE" : "CONNECTING";
}

function signalStrength(camera: Cam) {
  if (camera.status === "offline" || feedStates.value[camera.id] === "offline") {
    return 0;
  }
  if (camera.status === "warning") return 2;
  return feedStates.value[camera.id] === "live" ? 4 : 1;
}

function formatStorage(bytes = 0) {
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(0)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

async function refreshRecordingStates() {
  try {
    const response = await fetch("/stream-api/recordings");
    if (!response.ok) return;
    recordingStates.value = await response.json();
    recordingError.value = "";
  } catch {
    recordingError.value = "Recording service is offline";
  }
}

async function toggleRecording(camera: Cam) {
  recordingBusy.value[camera.id] = true;
  recordingError.value = "";
  const active = recordingStates.value[camera.id]?.recording;
  try {
    const response = await fetch(
      `/stream-api/recordings/${camera.id}/${active ? "stop" : "start"}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: active
          ? undefined
          : JSON.stringify({
              profile: recordingProfile.value,
              retention_days: retentionDays.value,
              max_storage_gb: maxStorageGb.value,
            }),
      },
    );
    if (!response.ok) {
      const detail = await response.json().catch(() => null);
      throw new Error(detail?.detail || "Unable to change recording state");
    }
    recordingStates.value[camera.id] = await response.json();
  } catch (error) {
    recordingError.value =
      error instanceof Error ? error.message : "Recording service unavailable";
  } finally {
    recordingBusy.value[camera.id] = false;
  }
}

async function refreshOnvifStates() {
  try {
    const response = await fetch("/stream-api/onvif/devices");
    if (response.ok) onvifStates.value = await response.json();
  } catch {
    // ONVIF is optional; cameras without it continue to play normally.
  }
}

async function refreshPrivacyStates() {
  try {
    const response = await fetch("/stream-api/tapo/devices");
    if (response.ok) privacyStates.value = await response.json();
  } catch {
    // Tapo hardware controls are optional.
  }
}

async function togglePrivacy(camera: Cam) {
  const enabled = privacyStates.value[camera.id]?.privacy_enabled ?? false;
  if (
    !enabled &&
    !window.confirm(
      `Enable hardware privacy mode for ${camera.name}? Streaming and recording will stop.`,
    )
  ) return;

  privacyBusy.value[camera.id] = true;
  privacyError.value = "";
  try {
    const response = await fetch(`/stream-api/tapo/${camera.id}/privacy`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: !enabled }),
    });
    const result = await response.json().catch(() => null);
    if (!response.ok) throw new Error(result?.detail || "Unable to change privacy mode");
    privacyStates.value[camera.id] = result;
    feedStates.value[camera.id] = result.privacy_enabled ? "offline" : "connecting";
    await refreshRecordingStates();
  } catch (error) {
    privacyError.value =
      error instanceof Error ? error.message : "Privacy control unavailable";
  } finally {
    privacyBusy.value[camera.id] = false;
  }
}

async function startPtz(cameraId: string, pan: number, tilt: number, zoom = 0) {
  movingCamera.value = cameraId;
  ptzError.value = "";
  try {
    const response = await fetch(`/stream-api/onvif/${cameraId}/ptz/move`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pan, tilt, zoom }),
    });
    if (!response.ok) {
      const result = await response.json().catch(() => null);
      throw new Error(result?.detail || "Unable to move camera");
    }
  } catch (error) {
    movingCamera.value = null;
    ptzError.value = error instanceof Error ? error.message : "ONVIF control unavailable";
  }
}

async function stopPtz(cameraId: string) {
  if (movingCamera.value !== cameraId) return;
  movingCamera.value = null;
  try {
    await fetch(`/stream-api/onvif/${cameraId}/ptz/stop`, { method: "POST" });
  } catch {
    ptzError.value = "Unable to stop camera movement";
  }
}

function connectEventStream() {
  eventSource?.close();
  eventSource = new EventSource("/stream-api/onvif/events");
  eventSource.onopen = () => {
    eventStreamConnected.value = true;
  };
  eventSource.onerror = () => {
    eventStreamConnected.value = false;
  };
  eventSource.onmessage = (message) => {
    const event = JSON.parse(message.data);
    const camera = cameras.value.find((item) => item.id === event.camera_id);
    liveEvents.value.unshift({
      id: event.id,
      camera: camera?.name ?? event.camera_id,
      type: event.type,
      severity: event.severity,
      status: event.active ? "active" : "cleared",
      occurred_at: event.occurred_at,
      active: event.active,
    });
    liveEvents.value = liveEvents.value.slice(0, 50);
  };
}
onMounted(async () => {
  try {
    const r = await fetch("/api/v1/dashboard");
    const d = await r.json();
    cameras.value = d.cameras;
    incidents.value = d.incidents;
  } catch {
    cameras.value = [
      {
        id: "cam-01",
        name: "Main Entrance",
        zone: "Building A",
        status: "online",
        recording: true,
        stream_url: "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8",
      },
      {
        id: "cam-02",
        name: "North Parking",
        zone: "Exterior",
        status: "online",
        recording: true,
        stream_url: "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8",
      },
      {
        id: "cam-03",
        name: "Loading Bay",
        zone: "Warehouse",
        status: "warning",
        recording: true,
        stream_url: "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8",
      },
      {
        id: "cam-04",
        name: "Server Room",
        zone: "Building B",
        status: "offline",
        recording: false,
        stream_url: null,
      },
    ];
  }
  await refreshRecordingStates();
  await refreshOnvifStates();
  await refreshPrivacyStates();
  connectEventStream();
  recordingPoll = setInterval(refreshRecordingStates, 15000);
});
onBeforeUnmount(() => {
  if (recordingPoll) clearInterval(recordingPoll);
  eventSource?.close();
  if (movingCamera.value) void stopPtz(movingCamera.value);
});
</script>
<template>
  <div class="min-h-screen bg-ink">
    <header
      class="flex h-16 items-center justify-between border-b border-line px-6"
    >
      <div class="flex items-center gap-3">
        <div
          class="grid size-9 place-items-center rounded-lg bg-signal text-ink"
        >
          <ShieldCheck :size="20" />
        </div>
        <div>
          <b class="tracking-[.18em]">SENTINEL</b>
          <p class="m-0 text-[10px] text-slate-500">VIDEO OPERATIONS CENTER</p>
        </div>
      </div>
      <div class="flex items-center gap-4 text-sm">
        <span class="flex items-center gap-2 text-signal"
          ><i class="size-2 rounded-full bg-signal animate-pulse" />SYSTEM
          OPERATIONAL</span
        ><button class="rounded-lg border border-line p-2">
          <Bell :size="18" /></button
        ><span
          class="grid size-9 place-items-center rounded-full bg-slate-700 font-bold"
          >OP</span
        >
      </div>
    </header>
    <main
      class="grid grid-cols-[230px_1fr_320px] gap-0 min-h-[calc(100vh-64px)]"
    >
      <aside class="border-r border-line p-4">
        <p class="px-3 text-xs font-semibold text-slate-500">WORKSPACE</p>
        <nav class="space-y-1">
          <button
            class="flex w-full items-center gap-3 rounded-lg bg-signal/10 px-3 py-2.5 text-signal"
          >
            <Grid2X2 :size="17" />Live grid</button
          ><button
            class="flex w-full items-center gap-3 px-3 py-2.5 text-slate-400"
          >
            <TriangleAlert :size="17" />Incidents
            <span class="ml-auto rounded bg-red-500 px-1.5 text-xs text-white"
              >3</span
            ></button
          ><button
            class="flex w-full items-center gap-3 px-3 py-2.5 text-slate-400"
          >
            <Camera :size="17" />Cameras
          </button>
        </nav>
        <div class="mt-8 rounded-xl border border-line bg-panel p-4">
          <p class="text-xs text-slate-500">CAMERA HEALTH</p>
          <div class="mt-3 flex items-end justify-between">
            <b class="text-3xl">{{ healthPercent }}%</b
            ><span class="text-xs text-signal"
              >{{ onlineCount }} / {{ cameras.length }} online</span
            >
          </div>
          <div class="mt-3 h-1.5 rounded bg-slate-800">
            <div
              class="h-full rounded bg-signal transition-all"
              :style="{ width: `${healthPercent}%` }"
            />
          </div>
        </div>
      </aside>
      <section class="p-6">
        <div class="mb-5 flex items-end justify-between">
          <div>
            <p class="m-0 text-xs tracking-[.2em] text-signal">
              LIVE OPERATIONS
            </p>
            <h1 class="my-1 text-2xl font-semibold">Camera overview</h1>
            <p class="m-0 text-sm text-slate-500">
              Monitor all active feeds across your properties.
            </p>
          </div>
          <div class="flex items-center gap-3">
            <div
              class="flex items-center rounded-lg border border-line bg-panel p-1"
              aria-label="Camera grid layout"
            >
              <button
                v-for="size in ([1, 4, 9] as const)"
                :key="size"
                type="button"
                class="min-w-9 rounded px-2.5 py-1.5 text-xs font-semibold transition"
                :class="
                  gridSize === size
                    ? 'bg-signal text-ink'
                    : 'text-slate-400 hover:text-white'
                "
                :aria-pressed="gridSize === size"
                @click="selectGridSize(size)"
              >
                {{ size }}
              </button>
            </div>
            <label
              class="flex items-center gap-2 rounded-lg border border-line bg-panel px-3 py-2 text-slate-500"
              ><Search :size="16" /><input
                v-model="query"
                class="bg-transparent outline-none"
                placeholder="Search cameras..."
            /></label>
          </div>
        </div>
        <div
          class="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-line bg-panel p-3"
        >
          <div class="flex items-center gap-2 pr-2 text-sm text-slate-300">
            <HardDrive :size="17" class="text-signal" />
            <div>
              <b class="block text-xs">24/7 recording</b>
              <span class="text-[10px] text-slate-500">Server/external storage</span>
            </div>
          </div>
          <label class="text-[10px] text-slate-500">
            STORAGE PROFILE
            <select
              v-model="recordingProfile"
              class="mt-1 block rounded border border-line bg-ink px-2 py-1.5 text-xs text-slate-200"
            >
              <option value="native">Native quality</option>
              <option value="efficient">Efficient HEVC</option>
              <option value="compact">Compact 720p</option>
            </select>
          </label>
          <label class="text-[10px] text-slate-500">
            RETENTION DAYS
            <input
              v-model.number="retentionDays"
              type="number"
              min="1"
              max="365"
              class="mt-1 block w-24 rounded border border-line bg-ink px-2 py-1.5 text-xs text-slate-200"
            />
          </label>
          <label class="text-[10px] text-slate-500">
            LIMIT / CAMERA
            <span class="mt-1 flex items-center rounded border border-line bg-ink">
              <input
                v-model.number="maxStorageGb"
                type="number"
                min="1"
                max="10000"
                class="w-20 bg-transparent px-2 py-1.5 text-xs text-slate-200 outline-none"
              />
              <span class="pr-2 text-xs">GB</span>
            </span>
          </label>
          <p v-if="recordingError" class="ml-auto text-xs text-red-400">
            {{ recordingError }}
          </p>
          <p v-else class="ml-auto max-w-56 text-right text-[10px] text-slate-500">
            Oldest segments are automatically removed at the selected limit.
          </p>
        </div>
        <div
          class="grid gap-4"
          :class="
            gridSize === 1
              ? 'grid-cols-1'
              : gridSize === 9
                ? 'grid-cols-3'
                : 'grid-cols-2'
          "
        >
          <article
            v-for="cam in gridCameras"
            :key="cam.id"
            :id="`camera-${cam.id}`"
            @click="selected = cam.id"
            class="camera-tile group overflow-hidden rounded-xl border bg-panel transition fullscreen:bg-panel"
            :class="selected === cam.id ? 'border-signal/60' : 'border-line'"
          >
            <div
              class="camera-media relative aspect-video bg-gradient-to-br from-slate-800 to-black"
            >
              <iframe
                v-if="cam.player_url && cam.status !== 'offline' && !privacyStates[cam.id]?.privacy_enabled"
                :src="cam.player_url"
                :title="`${cam.name} live stream`"
                allow="autoplay; fullscreen"
                allowfullscreen
                scrolling="no"
                class="h-full w-full border-0"
                @load="feedStates[cam.id] = 'live'"
              />
              <HlsPlayer
                v-else
                :src="cam.stream_url"
                :offline="cam.status === 'offline' || privacyStates[cam.id]?.privacy_enabled"
                @status="feedStates[cam.id] = $event"
              />
              <span
                class="absolute left-3 top-3 flex items-center gap-1.5 rounded bg-black/70 px-2 py-1 text-[10px]"
                ><i
                  class="size-1.5 rounded-full"
                  :class="
                    cam.status === 'online'
                      ? 'bg-signal'
                      : cam.status === 'warning'
                        ? 'bg-amber-400'
                        : 'bg-red-500'
                  "
                />{{ displayStatus(cam) }}</span
              ><div class="absolute right-3 top-3 flex items-center gap-2">
                <span
                  class="flex items-end gap-0.5 rounded bg-black/70 px-2 py-1"
                  :title="`${signalStrength(cam)}/4 connection strength`"
                >
                  <i
                    v-for="bar in 4"
                    :key="bar"
                    class="w-0.5 rounded-sm"
                    :class="bar <= signalStrength(cam) ? 'bg-signal' : 'bg-slate-600'"
                    :style="{ height: `${3 + bar * 2}px` }"
                  />
                  <span class="ml-1 text-[10px] text-white/80">WEBRTC</span>
                </span>
                <button
                  type="button"
                  class="flex items-center gap-1 rounded bg-black/70 px-2 py-1 text-[10px] disabled:cursor-not-allowed disabled:opacity-50"
                  :class="
                    recordingStates[cam.id]?.recording
                      ? 'text-red-400'
                      : 'text-slate-300'
                  "
                  :disabled="recordingBusy[cam.id] || cam.status === 'offline' || privacyStates[cam.id]?.privacy_enabled"
                  :title="
                    recordingStates[cam.id]?.recording
                      ? `Using ${formatStorage(recordingStates[cam.id]?.used_bytes)} · Stop recording`
                      : 'Start 24/7 recording'
                  "
                  @click.stop="toggleRecording(cam)"
                >
                  <i
                    class="size-2 rounded-full"
                    :class="
                      recordingStates[cam.id]?.recording
                        ? 'bg-red-500 animate-pulse'
                        : 'bg-slate-500'
                    "
                  />
                  {{
                    recordingBusy[cam.id]
                      ? 'WAIT'
                      : recordingStates[cam.id]?.recording
                        ? 'REC 24/7'
                        : 'START REC'
                  }}
                </button>
              </div>
              <div
                class="absolute bottom-3 left-3 text-xs font-mono text-white/80"
              >
                {{ new Date().toLocaleTimeString() }}
              </div>
            </div>
            <div class="flex items-center justify-between p-3">
              <div>
                <b class="text-sm">{{ cam.name }}</b>
                <p class="m-0 text-xs text-slate-500">
                  {{ cam.zone }} · {{ cam.id }}
                </p>
              </div>
              <div class="flex items-center gap-2">
                <button
                  v-if="privacyStates[cam.id]?.connected"
                  type="button"
                  class="flex items-center gap-1 rounded-lg border p-2 text-xs transition disabled:cursor-wait disabled:opacity-50"
                  :class="privacyStates[cam.id]?.privacy_enabled ? 'border-amber-400/50 text-amber-300' : 'border-line text-slate-400 hover:border-signal/60 hover:text-signal'"
                  :disabled="privacyBusy[cam.id]"
                  :title="privacyStates[cam.id]?.privacy_enabled ? 'Disable hardware privacy mode' : 'Enable hardware privacy mode'"
                  @click.stop="togglePrivacy(cam)"
                >
                  <component :is="privacyStates[cam.id]?.privacy_enabled ? EyeOff : Eye" :size="16" />
                  {{ privacyStates[cam.id]?.privacy_enabled ? 'PRIVATE' : 'PRIVACY' }}
                </button>
                <div
                  v-if="onvifStates[cam.id]?.ptz && !privacyStates[cam.id]?.privacy_enabled"
                  class="grid grid-cols-4 gap-1"
                  :aria-label="`${cam.name} movement controls`"
                  @click.stop
                >
                  <button
                    v-for="control in [
                      { label: 'Pan left', pan: -0.5, tilt: 0, zoom: 0, icon: ArrowLeft },
                      { label: 'Tilt up', pan: 0, tilt: 0.5, zoom: 0, icon: ArrowUp },
                      { label: 'Tilt down', pan: 0, tilt: -0.5, zoom: 0, icon: ArrowDown },
                      { label: 'Pan right', pan: 0.5, tilt: 0, zoom: 0, icon: ArrowRight },
                      { label: 'Zoom out', pan: 0, tilt: 0, zoom: -0.5, icon: ZoomOut },
                      { label: 'Zoom in', pan: 0, tilt: 0, zoom: 0.5, icon: ZoomIn },
                    ]"
                    :key="control.label"
                    type="button"
                    class="touch-none rounded border border-line p-1.5 text-slate-400 transition hover:border-signal/60 hover:text-signal active:bg-signal/10"
                    :aria-label="control.label"
                    :title="`${control.label} · hold to move`"
                    @pointerdown.prevent="startPtz(cam.id, control.pan, control.tilt, control.zoom)"
                    @pointerup.prevent="stopPtz(cam.id)"
                    @pointercancel="stopPtz(cam.id)"
                    @pointerleave="stopPtz(cam.id)"
                  >
                    <component :is="control.icon" :size="14" />
                  </button>
                </div>
                <Radio
                  :size="17"
                  :class="cam.status === 'offline' ? 'text-slate-600' : 'text-signal'"
                />
                <button
                  type="button"
                  class="rounded-lg border border-line p-2 text-slate-400 transition hover:border-signal/60 hover:text-signal"
                  :aria-label="`View ${cam.name} fullscreen`"
                  title="View fullscreen"
                  @click.stop="enterFullscreen(cam.id)"
                >
                  <Maximize2 :size="16" />
                </button>
              </div>
            </div>
            <p v-if="selected === cam.id && ptzError" class="m-0 px-3 pb-3 text-xs text-red-400">
              {{ ptzError }}
            </p>
            <p v-if="selected === cam.id && privacyError" class="m-0 px-3 pb-3 text-xs text-red-400">
              {{ privacyError }}
            </p>
          </article>
        </div>
      </section>
      <aside class="border-l border-line bg-[#0b0f14] p-5">
        <div class="flex items-center justify-between">
          <div>
            <p class="m-0 text-xs tracking-[.18em] text-slate-500">
              <i
                class="mr-1 inline-block size-1.5 rounded-full"
                :class="eventStreamConnected ? 'bg-signal animate-pulse' : 'bg-slate-600'"
              />EVENT STREAM
            </p>
            <h2 class="mt-1 text-lg">Live device events</h2>
          </div>
          <span
            class="rounded-full bg-red-500/10 px-2 py-1 text-xs text-red-400"
            >{{ activeEventCount }} active</span
          >
        </div>
        <div class="mt-4 space-y-3">
          <article
            v-for="i in eventItems"
            :key="i.id"
            class="rounded-xl border border-line bg-panel p-3"
          >
            <div class="flex justify-between">
              <span
                class="rounded px-2 py-1 text-[10px] font-bold uppercase"
                :class="
                  i.severity === 'high'
                    ? 'bg-red-500/15 text-red-400'
                    : i.severity === 'medium'
                      ? 'bg-amber-500/15 text-amber-300'
                      : 'bg-sky-500/15 text-sky-300'
                "
                >{{ i.severity }}</span
              ><span class="text-[10px] text-slate-500">{{ i.id }}</span>
            </div>
            <b class="mt-3 block text-sm">{{ i.type }}</b>
            <p class="mb-0 mt-1 text-xs text-slate-500">
              {{ i.camera }} ·
              {{
                new Date(i.occurred_at).toLocaleTimeString([], {
                  hour: "2-digit",
                  minute: "2-digit",
                })
              }}
            </p>
          </article>
        </div>
        <button
          class="mt-5 w-full rounded-lg border border-line py-2.5 text-xs text-slate-300"
        >
          Open incident console
        </button>
      </aside>
    </main>
  </div>
</template>

<style scoped>
.camera-tile:fullscreen {
  display: flex;
  flex-direction: column;
  width: 100vw;
  height: 100vh;
  border: 0;
  border-radius: 0;
}

.camera-tile:fullscreen .camera-media {
  flex: 1;
  min-height: 0;
  aspect-ratio: auto;
}
</style>
