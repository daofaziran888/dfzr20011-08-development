<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <span v-if="!onlineStatus" class="offline-badge" data-testid="offline-indicator">离线模式</span>
        <button v-if="!onlineStatus && hasOfflineQueue" class="btn" data-testid="sync-now" type="button" @click="triggerSync">
          同步离线数据({{ offlineQueueCount }})
        </button>
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.key === 'rectify'"
              class="link"
              type="button"
              :data-testid="`review-${row.id}`"
              @click="openReview(row)"
            >
              复核回执
            </button>
            <button
              v-if="meta.key === 'pollution'"
              class="link"
              type="button"
              :data-testid="`settlement-${row.id}`"
              @click="openSettlement(row)"
            >
              结案核对
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <section v-if="reviewDetail" class="review-panel" data-testid="review-panel">
      <header class="review-head">
        <h3>复核办理回执 · {{ reviewDetail.rectify['登记编号'] }}</h3>
        <button class="btn ghost" type="button" data-testid="review-close" @click="reviewDetail = null">收起</button>
      </header>
      <p class="review-note">
        结案只认「生效复核编号」对应的一轮；原验收的历史影像与迟到补证分别列出，不能互相顶替。
        <span v-if="activeOption">当前可据以办结：{{ activeOption.验收类型 }}（{{ activeOption.办理人 }}，{{ activeOption.影像编号 || '无影像' }}）。</span>
        <span v-else>当前没有可据以办结的验收。</span>
      </p>
      <div class="verify-grid">
        <article
          v-for="option in reviewDetail.verification_options"
          :key="`${option.验收类型}-${option.验收轮次}`"
          class="verify-card"
          :class="{ active: option.裁决 === '生效验收（据以结案）', pending: option.裁决 === '复核办理中（暂不可结案）' }"
          :data-testid="`verify-${option.验收轮次}`"
        >
          <header>
            <strong>{{ option.验收类型 }}</strong>
            <span class="verdict" :class="{ ok: option.裁决 === '生效验收（据以结案）', pending: option.裁决 === '复核办理中（暂不可结案）' }">{{ option.裁决 }}</span>
          </header>
          <dl>
            <dt>验收日期</dt><dd>{{ option.验收日期 || '—' }}</dd>
            <dt>办理人</dt><dd>{{ option.办理人 || '—' }}</dd>
            <dt>影像</dt><dd>{{ option.影像编号 || '—' }}</dd>
          </dl>
          <p class="verify-hint">{{ option.说明 }}</p>
        </article>
      </div>
      <table class="data-table receipt-table">
        <thead>
          <tr><th>回执编号</th><th>轮次</th><th>办理状态</th><th>下一办理人</th><th>生效标记</th><th>撤回信号</th></tr>
        </thead>
        <tbody>
          <tr v-for="receipt in reviewDetail.receipts" :key="receipt.回执编号" :data-testid="`receipt-${receipt.回执编号}`">
            <td>{{ receipt.回执编号 }}</td>
            <td>第{{ receipt.复核轮次 }}轮</td>
            <td>{{ receipt.办理状态 }}</td>
            <td>{{ receipt.下一办理人 || '—' }}</td>
            <td>{{ receipt.生效标记 || '—' }}</td>
            <td>{{ receipt.撤回信号 || '—' }}</td>
          </tr>
          <tr v-if="!reviewDetail.receipts.length">
            <td colspan="6" class="empty-state">尚未登记复核请求</td>
          </tr>
        </tbody>
      </table>
      <h4>验收证据（原验收 / 迟到补证分开留档）</h4>
      <ul class="evidence-list">
        <li v-for="item in reviewDetail.evidence" :key="String(item.id)" :data-testid="`evidence-${item.id}`">
          <strong>{{ item['证据类型'] }}</strong>
          <span>{{ item['拍摄/签署时间'] }} · 签署人 {{ item['签署人'] }} · 影像 {{ item['影像编号'] }}</span>
          <em>{{ item['证据状态'] }}</em>
        </li>
      </ul>
    </section>

    <section v-if="settlementDetail" class="review-panel" data-testid="settlement-panel">
      <header class="review-head">
        <h3>结案核对 · {{ settlementDetail.事件编号 || settlementDetail.event['登记编号'] }}</h3>
        <button class="btn ghost" type="button" data-testid="settlement-close" @click="settlementDetail = null">收起</button>
      </header>
      <p class="review-note">
        结论：<strong>{{ settlementDetail.结案结论 }}</strong>（{{ settlementDetail.结案依据 }}）；
        下一办理人 {{ settlementDetail.下一办理人.join('、') || '—' }}
      </p>
      <article v-for="item in settlementDetail.整改单" :key="item.整改单编号" class="verify-card">
        <header>
          <strong>整改单 {{ item.登记编号 }}</strong>
          <span class="verdict" :class="{ ok: item.结案结论 === '已结案' }">{{ item.结案结论 }}</span>
        </header>
        <dl>
          <dt>已受理复核</dt><dd>{{ item.已受理复核.join('、') || '—' }}</dd>
          <dt>生效复核</dt><dd>{{ item.生效复核?.回执编号 || '—' }}（{{ item.生效复核?.办理状态 || '无' }}）</dd>
          <dt>原验收</dt><dd>{{ item.原验收.验收日期 || '—' }} · {{ item.原验收.签署人 || '—' }} · {{ item.原验收.影像 || '—' }}</dd>
        </dl>
        <p class="verify-hint">
          <span v-for="option in item.验收裁决" :key="`${option.验收类型}-${option.验收轮次}`">
            {{ option.验收类型 }}：{{ option.裁决 }}；
          </span>
        </p>
        <p v-if="item.迟到补证.length" class="late-note">
          迟到补证：{{ lateEvidenceText(item.迟到补证) }}
        </p>
      </article>
    </section>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  loadPollutionSettlement,
  loadReviewReceipt,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { ReviewReceiptDetail, SettlementStatus } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'
import { enqueueOffline, isOnline, getOfflineQueue, syncOfflineQueue } from '@/utils/offline-queue'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const onlineStatus = ref(isOnline())
const reviewDetail = ref<ReviewReceiptDetail | null>(null)
const settlementDetail = ref<SettlementStatus | null>(null)
// 两份验收同时打开时，明确指出能据以办结的那一份
const activeOption = computed(() =>
  reviewDetail.value?.verification_options.find((option) => option.裁决 === '生效验收（据以结案）') ?? null,
)
const offlineQueueCount = ref(0)
const hasOfflineQueue = computed(() => offlineQueueCount.value > 0)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    // 离线模式：暂存到本地队列
    if (!onlineStatus.value) {
      enqueueOffline({
        module: meta.key,
        values: { ...createValues.value },
      })
      showCreate.value = false
      offlineQueueCount.value = getOfflineQueue().length
      errorMessage.value = '已暂存至离线队列，恢复网络后自动同步'
      creating.value = false
      return
    }
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

// 复核动作带回办理人、撤回信号与复核人；其余动作保持原有调用方式。
// 撤回信号按「整改单 + 轮次」固定，手机重复上报同一信号只会命中同一条回执。
function actionContext(action: string, row: EntryRow): Record<string, string> {
  if (meta.key !== 'rectify') return {}
  const handler = String(row['下一办理人'] || '值班员')
  const unit = String(row['责任单位'] || '')
  const round = String(row['验收轮次'] || 1)
  if (action === '申请复核') return { actor: '值班员', reviewer: handler }
  if (action === '撤回误验') {
    return { actor: unit || handler, signal_id: `SIG-${row.id}-R${round}` }
  }
  if (action === '复核签回') return { actor: handler }
  if (action === '结案确认') return { actor: handler }
  return {}
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const context = actionContext(action, row)
    const result = await applyAction(meta.key, Number(row.id), action, context)
    if (!result.ok) throw new Error(result.message)
    if (meta.key === 'rectify' && reviewDetail.value?.rectify.id === row.id) {
      reviewDetail.value = await loadReviewReceipt(Number(row.id))
    }
    await reload()
    errorMessage.value = result.message
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function openReview(row: EntryRow) {
  errorMessage.value = ''
  try {
    reviewDetail.value = await loadReviewReceipt(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复核回执读取失败'
  }
}

function lateEvidenceText(
  rows: { 影像编号: string; 证据状态: string }[],
): string {
  return rows.map((row) => `${row.影像编号} ${row.证据状态}`).join('；')
}

async function openSettlement(row: EntryRow) {
  errorMessage.value = ''
  try {
    settlementDetail.value = await loadPollutionSettlement(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '结案核对读取失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

async function triggerSync() {
  errorMessage.value = ''
  try {
    const result = await syncOfflineQueue()
    offlineQueueCount.value = getOfflineQueue().length
    if (result.synced > 0) {
      await reload()
    }
    if (result.failed > 0) {
      errorMessage.value = `同步完成：成功${result.synced}条，失败${result.failed}条`
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '同步失败'
  }
}

let checkInterval: ReturnType<typeof setInterval> | null = null

onMounted(() => {
  reload()
  offlineQueueCount.value = getOfflineQueue().length
  // 定期检查在线状态和队列
  checkInterval = setInterval(() => {
    onlineStatus.value = isOnline()
    offlineQueueCount.value = getOfflineQueue().length
  }, 3000)
})

onUnmounted(() => {
  if (checkInterval) {
    clearInterval(checkInterval)
    checkInterval = null
  }
})
</script>
