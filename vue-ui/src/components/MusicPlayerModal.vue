<script setup lang="ts">
import AppDialog from './AppDialog.vue'
import { useI18n } from 'vue-i18n'

import MusicPlayer from '@/components/MusicPlayer.vue'

defineProps({
  show: {
    type: Boolean,
    required: true,
  },
})

const emit = defineEmits(['close'])
const { t } = useI18n()
</script>

<template>
  <AppDialog v-if="show" :title="t('app.musicPlayer')" class="max-w-4xl" @close="emit('close')">
    <MusicPlayer />
  </AppDialog>
</template>
