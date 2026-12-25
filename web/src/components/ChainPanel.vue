<script setup lang="ts">
import { computed } from 'vue';
import { state, updateSetting } from '../store';
import ChainCard from './ChainCard.vue';

const SKIP_CN: Record<string, string> = {
  history_unknown: '缺少上一手历史，无法开展与走子历史相关的实验',
  not_triggered: '前置条件未触发',
  in_check: '当前被将军，相关实验不适用',
  level_off: '逻辑链已关闭',
  budget_exceeded: '探针预算不足',
  unsupported: '当前引擎不支持该实验',
  not_applicable: '局面条件不满足',
  no_candidates: '没有可考察的候选',
  invalid_position: '假设局面不合规则',
};

const expanded = computed(() => state.settings.chain_panel_expanded !== false);
const chain = computed(() => state.chain);
const probing = computed(() => state.status.stage === 'probing');
const liveSteps = computed(() => state.liveSteps);
const liveStepsDesc = computed(() => [...liveSteps.value].reverse());
const steps = computed(() => (chain.value ? chain.value.steps : []));
const stepsDesc = computed(() => [...steps.value].reverse());
const pending = computed(() => state.ui.chainPending);
const showLive = computed(() => pending.value && (probing.value || liveSteps.value.length > 0));
const progress = computed(() => state.status.probe_progress || { done: 0, total: 0 });

const summary = computed(() => {
  if (showLive.value) return `实验进行中，已完成 ${liveSteps.value.length} 步（最新在上）`;
  const c = chain.value;
  if (pending.value) return c ? `上一轮 ${c.steps.length} 步 · 等待新结果` : '等待新结果…';
  if (!c) return '';
  const parts = [`${c.steps.length} 步`];
  if (c.budget?.used_ms) parts.push(`用时 ${c.budget.used_ms} ms`);
  if (c.budget?.limit_ms) parts.push(`预算 ${c.budget.limit_ms} ms`);
  if (c.skipped?.length) parts.push(`跳过 ${c.skipped.length}`);
  return parts.join(' · ');
});

function toggleExpanded(): void {
  void updateSetting({ chain_panel_expanded: !expanded.value });
}

function skipReason(reason: string): string {
  return SKIP_CN[reason] || reason;
}

function checkCls(result: string): string {
  const r = String(result || '').toLowerCase();
  if (r === 'pass' || r === 'ok') return 'ok';
  if (r === 'fail') return 'danger';
  return 'warn';
}
</script>

<template>
  <section class="card">
    <div
      class="card-head"
      style="margin-bottom: 0; cursor: pointer"
      role="button"
      :aria-expanded="expanded"
      @click="toggleExpanded()"
    >
      <button class="btn small ghost" :title="expanded ? '收起逻辑链' : '展开逻辑链'">{{ expanded ? '▾' : '▸' }}</button>
      <span>逻辑链</span>
      <span class="badge blue" title="逻辑链中的每一步实验都由确定性 Pikafish 探针执行并可重放">来源 Pikafish</span>
      <span v-if="pending" class="badge warn" title="新一轮逻辑链正在计算，旧结果暂存"><span class="spinner"></span> 更新中</span>
      <span class="small muted">{{ summary }}</span>
      <span class="spacer"></span>
      <span class="small muted">{{ expanded ? '点击收起' : '点击展开' }}</span>
    </div>

    <div v-if="expanded" style="margin-top: 8px">
      <div v-if="!steps.length && !liveSteps.length && !pending" class="muted small">
        尚未运行逻辑链。分析时会自动运行确定性探针实验（假设 → 实验 → 数据 → 结论）。
      </div>

      <div
        v-else-if="pending && !showLive && !steps.length"
        class="muted small"
        style="display: flex; gap: 6px; align-items: center"
      >
        <span class="spinner"></span>
        主引擎分析中，完成后将自动运行探针实验…
      </div>

      <div v-else class="chain-list">
        <template v-if="showLive">
          <div class="small muted" style="display: flex; gap: 6px; align-items: center">
            <span class="spinner"></span>
            探针实验进行中，已完成 {{ liveSteps.length }} 步<template v-if="progress.done">（当前进度 {{ progress.done }}）</template>…
          </div>
          <ChainCard v-for="s in liveStepsDesc" :key="'live-' + s.id" :step="s" live />
          <template v-if="steps.length">
            <div class="chain-prev-sep">上一轮逻辑链（等待新结果替换）</div>
            <ChainCard v-for="s in stepsDesc" :key="'prev-' + s.id" :step="s" />
          </template>
        </template>
        <template v-else>
          <ChainCard v-for="s in stepsDesc" :key="s.id" :step="s" />
        </template>
      </div>

      <template v-if="chain && !showLive">
        <div v-if="chain.skipped?.length" class="chain-footer">
          <strong>未运行的实验（{{ chain.skipped.length }}）</strong>
          <div v-for="(sk, i) in chain.skipped" :key="'sk' + i" class="small">· {{ sk.probe }}：{{ skipReason(sk.reason) }}</div>
        </div>

        <div v-if="chain.consistency_checks?.length" class="chain-footer">
          <strong>一致性检查（{{ chain.consistency_checks.length }}）</strong>
          <div v-for="(ck, i) in chain.consistency_checks" :key="'ck' + i" class="check-row">
            <span class="badge" :class="checkCls(ck.result)">{{ ck.result }}</span>
            <span><span class="rule">{{ ck.rule }}</span><span class="small"> — {{ ck.note }}</span></span>
          </div>
        </div>

        <div v-if="chain.errors?.length" class="chain-footer" style="color: var(--danger)">
          <strong>错误记录</strong>
          <div v-for="(e, i) in chain.errors" :key="'er' + i" class="small">{{ e.code }} {{ e.message }}</div>
        </div>

        <div class="chain-footer">
          <span>
            链版本 {{ chain.chain_version }} · 引擎 {{ chain.engine_version || '—' }} · 探针 threads={{ chain.probe_config?.threads }} /
            hash={{ chain.probe_config?.hash_mb }}MB / 确定性={{ chain.probe_config?.deterministic ? '是' : '否' }}
          </span>
        </div>
      </template>
    </div>
  </section>
</template>
