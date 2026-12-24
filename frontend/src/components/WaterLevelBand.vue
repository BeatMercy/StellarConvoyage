<script setup>
import { computed } from 'vue'
import { fmtPct, zoneBorder, zoneTint, zoneVar } from '../utils/format'

const props = defineProps({
  zones: { type: Array, default: () => [] },
  zone: { type: Object, default: null },
  rate: { type: Number, default: null },
})

const markerLeft = computed(() => {
  const count = props.zones.length || 4
  const index = Math.max(
    0,
    props.zones.findIndex((item) => item.level === props.zone?.level),
  )
  const position = Number.isFinite(props.zone?.positionPct) ? props.zone.positionPct : 0.5
  return ((index + Math.min(Math.max(position, 0), 1)) / count) * 100
})

function segStyle(zone) {
  return {
    '--zone-color': zoneVar(zone.level),
    '--zone-tint': zoneTint(zone.level),
    '--zone-border': zoneBorder(zone.level),
  }
}
</script>

<template>
  <div class="water-band">
    <div class="water-track">
      <div class="water-marker" :style="{ left: `${markerLeft}%` }">
        <span class="water-marker-label">{{ fmtPct(rate, 2) }}</span>
      </div>
      <div
        v-for="item in zones"
        :key="item.id"
        class="water-seg"
        :class="{ active: item.level === zone?.level }"
        :style="segStyle(item)"
      >
        <div class="water-seg-top">
          <span>{{ item.shortName }}</span>
          <span class="mono">{{ item.rangeLabel }}</span>
        </div>
        <div class="water-seg-name">{{ item.name }}</div>
        <div class="water-seg-band">25bp ≈ {{ item.bandLabel }}</div>
      </div>
    </div>
    <div v-if="zone" class="water-caption">
      <div class="water-desc">
        <strong>{{ zone.name }}</strong>
        <span class="muted"> · {{ zone.description }}</span>
      </div>
      <div class="strategy">
        <span class="chip teal">策略</span>
        <span>{{ zone.strategy }}</span>
      </div>
    </div>
  </div>
</template>
