<script setup lang="ts">
import { useReaderText } from './readerText'
const { text } = useReaderText()
defineProps<{ state: 'failed' | 'loading' | 'empty' | 'following' | 'hidden' }>()
defineEmits<{ retry: []; all: []; follow: []; sort: [] }>()
</script>
<template>
  <section class="feed-status" role="status" :class="state">
    <div>
      <img
        v-if="state === 'loading'"
        class="spinning"
        width="26"
        height="26"
        src="./art/ArrowPath.svg"
        alt=""
      />
      <img v-else-if="state === 'failed'" src="./art/ReaderExclamationCircle.svg" alt="" />
      <img v-else src="./art/ReaderInbox.svg" alt="" />
    </div>
    <template v-if="state === 'loading'">
      <h2>{{ text('正在更新榜单…', 'Updating boards…') }}</h2>
      <p>{{ text('正在获取各平台的最新排名。', 'Getting the latest rankings.') }}</p>
    </template>
    <template v-else-if="state === 'failed'">
      <h2>{{ text('榜单加载失败', 'Could not load boards') }}</h2>
      <p>{{ text('请检查网络连接，稍后再试。', 'Check your connection and try again.') }}</p>
      <button @click="$emit('retry')">{{ text('重新加载', 'Reload') }}</button>
    </template>
    <template v-else-if="state === 'following'">
      <h2>{{ text('还没有关注的榜单', 'No boards followed yet') }}</h2>
      <button @click="$emit('follow')">{{ text('选择关注的平台', 'Choose platforms') }}</button>
    </template>
    <template v-else-if="state === 'hidden'">
      <h2>{{ text('所有榜单已隐藏', 'All boards are hidden') }}</h2>
      <button @click="$emit('sort')">{{ text('板块排序', 'Board order') }}</button>
    </template>
    <template v-else>
      <h2>{{ text('暂无数据', 'No data') }}</h2>
      <p>
        {{
          text(
            '这个分类下还没有榜单，先去看看其他热点吧。',
            'No boards in this category yet. Explore other topics.',
          )
        }}
      </p>
      <button @click="$emit('all')">{{ text('全部榜单', 'All boards') }}</button>
    </template>
  </section>
</template>
<style scoped>
section {
  text-align: center;
}
p {
  max-width: 100%;
}
button {
  background: var(--ink);
  color: var(--paper);
  border-radius: 6px;
  min-height: 42px;
  padding: 9px 18px;
}
button:hover {
  opacity: 0.85;
}
@media (max-width: 760px) {
  section {
    height: min(420px, 64vh);
    line-height: 24px;
  }
  section h2 {
    line-height: 34px;
  }
  p {
    width: 300px;
  }
}
</style>
