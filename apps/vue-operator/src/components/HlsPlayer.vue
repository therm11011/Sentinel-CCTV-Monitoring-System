<script setup lang="ts">
import Hls from "hls.js";
import { onBeforeUnmount, onMounted, ref, watch } from "vue";

const props = defineProps<{ src: string | null; offline?: boolean }>();
const emit = defineEmits<{
  status: [value: "connecting" | "live" | "offline"];
}>();
const video = ref<HTMLVideoElement | null>(null);
const failed = ref(false);
const reconnecting = ref(false);
let hls: Hls | null = null;
let playbackGuard: (() => void) | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let reconnectAttempt = 0;

const MAX_RECONNECT_DELAY_MS = 15_000;

function clearReconnectTimer() {
  if (reconnectTimer) clearTimeout(reconnectTimer);
  reconnectTimer = null;
}

function teardownStream() {
  hls?.destroy();
  hls = null;
  if (video.value) {
    video.value.pause();
    video.value.removeAttribute("src");
    video.value.load();
  }
}

function scheduleReconnect() {
  if (!props.src || props.offline || reconnecting.value || reconnectTimer) return;

  failed.value = true;
  reconnecting.value = true;
  emit("status", "connecting");
  teardownStream();

  const delay = Math.min(1_000 * 2 ** reconnectAttempt, MAX_RECONNECT_DELAY_MS);
  reconnectAttempt += 1;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    load(false);
  }, delay);
}
function detachPlaybackGuard() {
  if (!video.value || !playbackGuard) return;

  video.value.removeEventListener("pause", playbackGuard);
  video.value.removeEventListener("ended", playbackGuard);
  playbackGuard = null;
}

function attachPlaybackGuard() {
  if (!video.value || playbackGuard) return;

  playbackGuard = () => {
    if (!video.value || !video.value.paused) return;
    void video.value.play().catch(() => undefined);
  };

  video.value.addEventListener("pause", playbackGuard);
  video.value.addEventListener("ended", playbackGuard);
}

function destroy() {
  clearReconnectTimer();
  detachPlaybackGuard();
  teardownStream();
}

function load(resetAttempts = true) {
  clearReconnectTimer();
  teardownStream();
  if (resetAttempts) reconnectAttempt = 0;
  failed.value = false;
  reconnecting.value = false;
  if (!video.value || !props.src || props.offline) {
    detachPlaybackGuard();
    emit("status", "offline");
    return;
  }

  attachPlaybackGuard();
  emit("status", "connecting");

  if (video.value.canPlayType("application/vnd.apple.mpegurl")) {
    video.value.src = props.src;
    void video.value.play().catch(() => undefined);
    return;
  }

  if (!Hls.isSupported()) {
    failed.value = true;
    emit("status", "offline");
    return;
  }

  hls = new Hls({
    enableWorker: true,
    liveSyncDurationCount: 2,
    liveMaxLatencyDurationCount: 5,
  });
  hls.on(Hls.Events.ERROR, (_event, data) => {
    if (data.fatal) scheduleReconnect();
  });
  hls.loadSource(props.src);
  hls.attachMedia(video.value);
}

function markLive() {
  reconnectAttempt = 0;
  failed.value = false;
  reconnecting.value = false;
  emit("status", "live");
}

function reconnectNow() {
  if (!props.src || props.offline) return;
  reconnectAttempt = 0;
  load(false);
}

onMounted(() => {
  window.addEventListener("online", reconnectNow);
  load();
});
watch(() => [props.src, props.offline], () => load());
onBeforeUnmount(() => {
  window.removeEventListener("online", reconnectNow);
  destroy();
});
</script>

<template>
  <video
    v-show="src && !offline && !failed"
    ref="video"
    autoplay
    muted
    playsinline
    @playing="markLive"
    @waiting="emit('status', 'connecting')"
    @error="scheduleReconnect"
    @stalled="scheduleReconnect"
    class="h-full w-full object-cover"
  />
  <div
    v-if="!src || offline || failed"
    class="absolute inset-0 grid place-items-center bg-gradient-to-br from-slate-800 to-black text-center text-xs text-slate-500"
  >
    <span>{{ reconnecting ? "RECONNECTING…" : failed ? "STREAM UNAVAILABLE" : "FEED UNAVAILABLE" }}</span>
  </div>
</template>
