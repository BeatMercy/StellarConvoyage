<script setup>
defineProps({
  source: { type: String, default: 'none' },
  label: { type: String, default: '' },
})
</script>

<template>
  <span class="badge" :class="source">
    <i class="badge-dot"></i>
    {{ label }}
  </span>
</template>
