<script setup lang="ts">
import { computed } from 'vue';
import { clearProbe, state } from '../store';

const pv = computed(() => state.probeView);
</script>

<template>
  <div v-if="pv" class="banner" :class="pv.is_counterfactual ? 'cf' : 'blue'">
    <strong>{{ pv.is_counterfactual ? '假设局面（反事实）' : '探针局面' }}</strong>
    <span>{{ pv.caption || pv.probe }}</span>
    <span v-if="pv.hypothesis" class="small">假设：{{ pv.hypothesis }}</span>
    <span style="flex: 1"></span>
    <button class="btn small" title="回到真实棋盘局面" @click="clearProbe()">返回真实局面</button>
  </div>
</template>
