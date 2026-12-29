<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, computed, nextTick } from 'vue'
import { getMusic } from '@/api/hotRank'
import { safeExternalUrl } from '@/utils/safeAgentContent'
import ToolSheet from './ToolSheet.vue'
import { useReaderText } from './readerText'
import playIcon from './tools/player-Play.svg'
import pauseIcon from './tools/player-Pause.svg'
const emit = defineEmits<{ close: [] }>()
const { text } = useReaderText()
const loading = ref(true),
  playing = ref(false),
  waiting = ref(false),
  playbackError = ref(false)
const playLabel = computed(() => {
  if (waiting.value) return text('取消加载', 'Cancel loading')
  return playing.value ? text('暂停', 'Pause') : text('播放', 'Play')
})
const tracks = ref<{ title: string; url: string }[]>([])
const selected = ref(0)
const current = computed(() => tracks.value[selected.value])
const player = ref<HTMLAudioElement>()
const playlist = ref<HTMLOListElement>()
function revealSelected() {
  const list = playlist.value
  const row = list?.children[selected.value] as HTMLElement | undefined
  if (!list || !row) return
  const top = row.offsetTop
  if (top < list.scrollTop) list.scrollTop = top
  else if (top + row.offsetHeight > list.scrollTop + list.clientHeight)
    list.scrollTop = top + row.offsetHeight - list.clientHeight
}
const volume = ref(60)
let request = 0
async function fetchList() {
  loading.value = true
  try {
    const res = await getMusic()
    // Only allow files from the site's own library. Nothing is loaded until Play.
    tracks.value = res.data.flatMap((item) => {
      const url = safeExternalUrl(item.url)
      if (!url || new URL(url).origin !== 'https://oss.datehoer.com') return []
      return [{ title: item.title, url }]
    })
  } catch {
    tracks.value = []
  } finally {
    loading.value = false
  }
}
onMounted(fetchList)
onBeforeUnmount(() => {
  request++
  const el = player.value
  if (!el) return
  el.pause()
  el.removeAttribute('src')
  el.load()
})
function audioFailed() {
  if (!player.value?.hasAttribute('src')) return
  playing.value = false
  waiting.value = false
  playbackError.value = true
}
function onPlaying() {
  if (player.value?.paused || playbackError.value) return
  playing.value = true
  waiting.value = false
}
function onPause() {
  if (!player.value?.paused) return
  playing.value = false
  waiting.value = false
}
async function play(i: number) {
  const el = player.value
  if (!el || !tracks.value.length) return
  const id = ++request
  if (selected.value === i && (waiting.value || (playing.value && !el.ended))) {
    el.pause()
    playing.value = false
    waiting.value = false
    return
  }
  selected.value = (i + tracks.value.length) % tracks.value.length
  if (!current.value) return
  void nextTick(revealSelected)
  if (el.src !== current.value.url || playbackError.value) el.src = current.value.url
  waiting.value = true
  playbackError.value = false
  el.volume = volume.value / 100
  try {
    await el.play()
  } catch {
    if (id === request) {
      playbackError.value = true
      playing.value = false
    }
  } finally {
    if (id === request) waiting.value = false
  }
}
</script>
<template>
  <ToolSheet :title="text('音乐播放器', 'Music player')" wide @close="emit('close')">
    <div class="music-body">
      <div v-if="loading" role="status" class="tool-loading">
        {{ text('正在读取歌单…', 'Loading playlist…') }}
      </div>
      <div v-else-if="!tracks.length" role="alert" class="unavailable">
        {{ text('暂时无法获取歌单。', 'The playlist is unavailable.') }}
        <button class="retry" @click="fetchList">{{ text('重试', 'Retry') }}</button>
      </div>
      <template v-else-if="current">
        <div class="meta">
          <span>{{ text('阅读歌单', 'Reading playlist') }}</span
          >{{ text(tracks.length + ' 首', tracks.length + ' tracks') }}
        </div>
        <ol ref="playlist" class="playlist">
          <li v-for="(track, i) in tracks" :key="i">
            <button
              :aria-pressed="selected === i"
              :aria-busy="waiting && selected === i"
              @click="play(i)"
            >
              <span>{{ String(i + 1).padStart(2, '0') }}</span
              ><strong>{{ track.title }}</strong>
              <i v-if="waiting && selected === i" class="busy-wheel" aria-hidden="true" /><img
                v-else
                width="18"
                height="18"
                :src="playing && selected === i ? pauseIcon : playIcon"
                alt=""
              />
            </button>
          </li>
        </ol>
        <div class="controls">
          <div class="track">
            <img width="24" height="24" src="./tools/player-MusicalNote.svg" alt="" />
            <b v-if="playbackError" role="alert" class="failure">{{
              text(
                '无法播放，请重试或切换曲目。',
                'Unable to play. Try again or select another track.',
              )
            }}</b>
            <b v-else>{{ current.title }}</b>
            <button :aria-label="text('上一首', 'Previous track')" @click="play(selected - 1)">
              <img width="18" height="18" src="./tools/player-Backward.svg" alt="" />
            </button>
            <button
              class="play"
              :aria-label="playLabel"
              :aria-busy="waiting"
              @click="play(selected)"
            >
              <i v-if="waiting" class="busy-wheel" aria-hidden="true" />
              <img
                v-else-if="playing"
                width="20"
                height="20"
                src="./tools/player-Pause1.svg"
                alt=""
              /><img v-else class="play-icon" width="18" height="18" :src="playIcon" alt="" />
            </button>
            <button :aria-label="text('下一首', 'Next track')" @click="play(selected + 1)">
              <img width="18" height="18" src="./tools/player-Forward.svg" alt="" />
            </button>
          </div>
          <label
            ><img width="20" height="20" src="./tools/player-SpeakerWave.svg" alt="" /><input
              type="range"
              :style="{ '--level': volume + '%' }"
              min="0"
              max="100"
              v-model.number="volume"
              :aria-label="text('音量', 'Volume')"
              @input="
                player && (player.volume = Number(($event.target as HTMLInputElement).value) / 100)
              "
            /><span>{{ volume }}%</span></label
          >
        </div>
      </template>
    </div>
    <audio
      ref="player"
      preload="none"
      @playing="onPlaying"
      @pause="onPause"
      @waiting="waiting = !player?.paused && !playbackError"
      @error="audioFailed"
      @ended="play(selected + 1)"
    />
  </ToolSheet>
</template>
<style scoped>
.music-body {
  --list-height: clamp(122px, 100dvh - 330px, 366px);
  --controls-height: 124px;
}
.unavailable,
.music-body .tool-loading {
  /* Match the list, metadata, margins, and controls from the first frame. */
  height: calc(var(--list-height) + 22px + 40px + var(--controls-height));
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 8px;
  align-content: center;
}
.meta,
.track,
label,
.playlist button,
.track button {
  display: flex;
  align-items: center;
}
.meta,
label {
  font-size: var(--text-meta);
  line-height: 22px;
  color: var(--muted);
}
.meta {
  padding: 0 16px;
  justify-content: space-between;
}
.playlist {
  margin: 20px 0;
  overflow: auto;
  position: relative;
  overscroll-behavior: contain;
  height: var(--list-height);
}
.playlist li {
  border-top: 1px solid var(--rule);
}
.playlist button {
  width: 100%;
  padding: 9px 16px;
  min-height: 60px;
  text-align: left;
}
.playlist span {
  font:
    var(--text-body) / 24px 'Source Serif 4',
    serif;
  color: var(--muted);
  width: 34px;
  flex: none;
}
strong {
  flex: 1;
  font-weight: 400;
  padding-right: 8px;
}
strong,
b {
  overflow-wrap: anywhere;
}
button[aria-pressed='true'] {
  background: var(--highlight);
}
.retry,
button[aria-pressed='true'],
button[aria-pressed='true'] span,
button:hover {
  color: var(--accent);
}
.controls {
  min-height: var(--controls-height);
  background: var(--wash);
  border-radius: 8px;
  padding: 18px 16px;
}
.track {
  min-height: 44px;
}
.track b {
  font: 500 var(--text-body) / 22px var(--sans);
  margin: 0 12px;
  flex: 1;
  min-width: 0;
  display: -webkit-box;
  overflow: hidden;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}
.track .failure {
  color: var(--accent);
  font: var(--text-meta) / 22px var(--sans);
}
.track button {
  flex: none;
  justify-content: center;
  width: 40px;
  height: 40px;
}
.track button:last-child {
  margin-right: -11px;
}
.track .play {
  margin-inline: 5px;
}
.play {
  background: #191815;
  border-radius: 50%;
}
.play .busy-wheel {
  width: 18px;
  height: 18px;
  border-color: rgb(255 255 255 / 35%);
  border-top-color: white;
}
.play-icon {
  filter: brightness(0) invert(1);
}
label {
  margin-top: 16px;
  gap: 23px;
}
input {
  width: 0;
  flex: 1;
  min-width: 0;
  appearance: none;
  height: 28px;
  background: linear-gradient(to right, var(--accent) 0 var(--level), var(--rule) var(--level) 100%)
    center/100% 4px no-repeat;
  accent-color: var(--accent);
  cursor: pointer;
}
input::-webkit-slider-thumb {
  appearance: none;
  border-radius: 100%;
  background: var(--accent);
  width: 12px;
  height: 12px;
}
input::-moz-range-thumb {
  border: none;
  border-radius: 100%;
  background: var(--accent);
  width: 12px;
  height: 12px;
}
label span {
  width: 30px;
  overflow: visible;
  display: flex;
  justify-content: end;
  text-align: right;
}
.dark .track button:not(.play) img,
.dark label img,
.dark .playlist img {
  filter: brightness(1.8);
}
@media (max-width: 369px) {
  .music-body {
    --controls-height: 120px;
  }
  .controls {
    padding: 16px 10px;
  }
  .track b {
    margin-inline: 6px;
  }
  .track button {
    width: 36px;
    height: 36px;
  }
  .track .play {
    margin-inline: 1px;
  }
  .track button:last-child {
    margin-right: -6px;
  }
  .track > img {
    display: none;
  }
}
</style>
