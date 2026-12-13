<script setup lang="ts">
defineProps({ label: { type: String, required: true } })
</script>

<template>
  <button type="button" class="tool-button" :title="label" :aria-label="label">
    <slot />
  </button>
</template>
