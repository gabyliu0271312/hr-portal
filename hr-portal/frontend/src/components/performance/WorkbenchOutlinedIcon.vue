<template>
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <template v-if="kind === 'result'">
      <path d="M8 4H5.5A1.5 1.5 0 0 0 4 5.5v14A1.5 1.5 0 0 0 5.5 21H12m4-17h2.5A1.5 1.5 0 0 1 20 5.5V11M8 9h8m-8 4h4m-4 4h2m9 1.5 2 2" />
      <rect x="8" y="2.5" width="8" height="3.5" rx="1" />
      <circle cx="16.5" cy="16" r="3.5" />
    </template>
    <template v-else-if="kind === 'focus'">
      <circle cx="9" cy="6" r="3" />
      <path d="M3 20v-2a6 6 0 0 1 8.5-5.45M17 12l1.3 3 3.2.3-2.4 2.2.7 3.2-2.8-1.7-2.8 1.7.7-3.2-2.4-2.2 3.2-.3z" />
    </template>
    <g v-else-if="kind === 'workflow'" fill="currentColor" stroke="none" fill-rule="evenodd" data-icon="WorkbenchWorkflow">
      <path d="M11.2 9.2h1.6v2h5v4.2h-1.6v-2.6H7.8v2.6H6.2v-4.2h5z" />
      <path v-for="[x, y] in [[0, 0], [-5, 12.4], [5, 12.4]]" :key="x" :transform="`translate(${x} ${y})`" d="M9.6 1.4h4.8a2 2 0 0 1 2 2v4.8a2 2 0 0 1-2 2H9.6a2 2 0 0 1-2-2V3.4a2 2 0 0 1 2-2Zm0 1.6a.4.4 0 0 0-.4.4v4.8c0 .22.18.4.4.4h4.8a.4.4 0 0 0 .4-.4V3.4a.4.4 0 0 0-.4-.4Z" />
    </g>
    <template v-else>
      <path d="M3 10a9 9 0 0 1 14-5l2 2m0-3v3h-3m5 7a9 9 0 0 1-14 5l-2-2m0 3v-3h3" />
      <text x="12" y="14.5" fill="currentColor" stroke="none" font-size="7" font-weight="700" text-anchor="middle">360°</text>
    </template>
  </svg>
</template>

<script setup lang="ts">
defineProps<{ kind: 'result' | 'focus' | 'feedback' | 'workflow' }>()
</script>
