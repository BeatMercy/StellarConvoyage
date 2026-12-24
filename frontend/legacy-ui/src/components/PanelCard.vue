<script setup>
defineProps({
  title: { type: String, default: '' },
  subtitle: { type: String, default: '' },
  flush: { type: Boolean, default: false },
  tight: { type: Boolean, default: false },
})
</script>

<template>
  <section class="panel">
    <header v-if="title || $slots.actions || $slots.titleExtra" class="panel-head">
      <div>
        <h2 class="panel-title">
          {{ title }}
          <slot name="titleExtra" />
        </h2>
        <p v-if="subtitle" class="panel-subtitle">{{ subtitle }}</p>
      </div>
      <div v-if="$slots.actions" class="panel-actions">
        <slot name="actions" />
      </div>
    </header>
    <div class="panel-body" :class="{ flush, tight }">
      <slot />
    </div>
    <footer v-if="$slots.footer" class="panel-foot">
      <slot name="footer" />
    </footer>
  </section>
</template>
