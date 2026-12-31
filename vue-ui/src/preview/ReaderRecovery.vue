<script setup lang="ts">
import { ref } from 'vue'
import ReaderLogin from './ReaderLogin.vue'
import ToolSheet from './ToolSheet.vue'
import { useReaderText } from './readerText'
import { cancelRecovery, recovery } from './readerAccount'

const { en, text } = useReaderText()
const login = ref<InstanceType<typeof ReaderLogin>>()
</script>

<template>
  <ToolSheet
    v-if="recovery"
    class="reader-recovery"
    :title="
      login?.enteringCode ? text('输入验证码', 'Enter code') : text('请重新登录', 'Sign in again')
    "
    :lang="en ? 'en' : 'zh-CN'"
    @close="cancelRecovery"
  >
    <section class="press-live membership">
      <ReaderLogin ref="login" :recover="recovery.email" />
      <button type="button" class="leave" data-action="recovery-cancel" @click="cancelRecovery">
        {{ text('放弃未保存的更改，继续浏览', 'Discard unsaved changes and browse as a guest') }}
      </button>
    </section>
  </ToolSheet>
</template>

<style scoped>
.reader-recovery section {
  width: 100%;
  min-height: 0;
  overflow-y: auto;
  padding: 0 4px;
}
.leave {
  margin-top: 16px;
  border-top: 1px solid var(--rule);
  width: 100%;
  padding-top: 14px;
  text-align: left;
  min-height: 44px;
  font-size: var(--text-meta);
  color: var(--muted);
}
</style>
