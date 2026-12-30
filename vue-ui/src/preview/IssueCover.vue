<script setup lang="ts">
import { ref } from 'vue'
import type { Issue } from './newsletter'
import { useIssueText } from './newsletter'

defineProps<{ issue: Issue }>()
const missing = ref(false)
const { date } = useIssueText()
</script>

<template>
  <div class="issue-cover" aria-hidden="true">
    <img
      v-if="issue.cover && !missing"
      :src="issue.cover"
      alt=""
      width="566"
      height="800"
      @error="missing = true"
    />
    <div v-else class="type-cover">
      <div class="cover-label">
        <span>№ {{ issue.number }}</span
        >{{ issue.date.slice(0, 4) }}
      </div>
      <strong
        >HotDay<i>{{ issue.slot === 'morning' ? 'am' : 'pm' }}</i></strong
      >
      <div class="cover-art" :class="issue.slot"></div>
      <div>{{ date(issue.date) }}</div>
    </div>
  </div>
</template>

<style scoped>
.issue-cover {
  container-type: inline-size;
  aspect-ratio: 566/800;
  width: 100%;
  background: color-mix(in srgb, var(--ink) 6%, transparent);
  box-shadow:
    0 2px 5px #11243e12,
    0 12px 32px #11243e0c;
}
.issue-cover img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.type-cover {
  height: 100%;
  display: flex;
  flex-direction: column;
  gap: 3cqw;
  justify-content: space-between;
  padding: 6cqw;
  font: 500 5cqw/1.5 var(--serif);
  background: #ffedc9;
  color: #11243e;
  text-align: center;
}
.cover-label {
  display: flex;
  justify-content: space-between;
  border-bottom: 1px solid currentColor;
  padding-bottom: 2cqw;
}
.type-cover strong {
  font:
    400 21cqw/1 'DM Serif Display',
    serif;
  letter-spacing: -1.2cqw;
}
.type-cover i {
  color: #ac321d;
  font-size: 11cqw;
}
.cover-art {
  flex: 1;
  background:
    repeating-linear-gradient(0deg, #11243e 0 0.5cqw, transparent 0.5cqw 2.5cqw) bottom/100% 38%
      no-repeat,
    radial-gradient(circle at 50% 62%, #b13a24 0 25cqw, transparent 25.4cqw);
}
.evening {
  transform: rotate(180deg);
}
</style>
