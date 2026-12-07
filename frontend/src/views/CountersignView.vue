<template>
  <section class="page cs-page" data-testid="countersign-page">
    <header class="page-head">
      <div>
        <h2>跨境联防会签</h2>
        <p class="page-desc">
          联防负责人面向指定会议和单位签发报送会签凭据；单位代表凭会议+单位范围的授权签认，
          换代理时凭单位登记的交接授权完成纸件交接与未受理材料补签。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn" to="/data_reporting/4" data-testid="cs-goto-reporting-4">
          打开信息报送收件详情（演示凭据）
        </RouterLink>
        <button class="btn" type="button" data-testid="cs-refresh" :disabled="loading" @click="reload">
          {{ loading ? '加载中…' : '刷新' }}
        </button>
        <button class="btn ghost" type="button" data-testid="cs-reset-demo" @click="resetDemo">
          重置演练数据
        </button>
      </div>
    </header>

    <p v-if="pageMessage" class="cs-banner" :class="pageMessage.type" data-testid="cs-page-message">
      {{ pageMessage.text }}
    </p>

    <div class="filter-bar cs-meeting-bar">
      <label class="filter-item">
        <span>选择联防会议（本轮）</span>
        <select
          v-model.number="meetingId"
          class="cs-select"
          data-testid="cs-meeting-select"
          @change="onMeetingChange"
        >
          <option v-for="meeting in state?.meetings ?? []" :key="meeting.id" :value="meeting.id">
            {{ meeting.code }} · {{ meeting.title }}（{{ meeting.status }}）
          </option>
        </select>
      </label>
      <div v-if="meeting" class="cs-meeting-meta">
        <span class="badge brand">负责人：{{ meeting.leader }}</span>
        <span class="badge">日期：{{ meeting.meeting_date }}</span>
        <span class="badge">区域：{{ meeting.region || '—' }}</span>
        <span class="badge ok">已签 {{ meeting.signed_unit_count }} / {{ meeting.units.length }}</span>
        <span class="badge warn">待办 {{ meeting.pending_unit_count }}</span>
        <RouterLink v-if="meeting.cross_border_id" class="link" :to="`/cross_border`">
          查看联防档案 #{{ meeting.cross_border_id }}
        </RouterLink>
      </div>
      <button class="btn primary" type="button" data-testid="cs-issue-open" @click="openIssue">
        联防负责人签发会签凭据
      </button>
    </div>

    <!-- 会签凭据 -->
    <section class="cs-panel" data-testid="cs-credential-panel">
      <h3>报送会签凭据（识别待签单位与签收席）</h3>
      <div v-if="meeting?.credentials.length" class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>凭据编号</th><th>签发人/时间</th><th>状态</th><th>指定单位/签收席</th>
              <th>收件办理</th><th>信息报送</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="cred in meeting.credentials" :key="cred.id" :data-testid="`cs-credential-row-${cred.id}`">
              <td><strong>{{ cred.code }}</strong><div class="cs-sub">{{ cred.title }}</div></td>
              <td>{{ cred.issued_by }}<div class="cs-sub">{{ cred.issued_at }}</div></td>
              <td><span class="badge" :class="cred.status === '已作废' ? 'muted' : 'ok'">{{ cred.status }}</span></td>
              <td>
                <div v-for="u in cred.units" :key="u.unit_name" class="cs-cred-unit">
                  {{ u.unit_name }}<span v-if="u.alias">（{{ u.alias }}）</span>
                  <span class="cs-sub"> · {{ u.seat_name }}</span>
                </div>
              </td>
              <td>
                <template v-if="cred.receiving">
                  {{ cred.receiving.clerk }}<div class="cs-sub">{{ cred.receiving.received_at }}</div>
                </template>
                <span v-else class="cs-muted">尚未收件确认</span>
              </td>
              <td>
                <RouterLink v-if="cred.reporting_id" class="link" :to="`/data_reporting/${cred.reporting_id}`"
                  :data-testid="`cs-reporting-link-${cred.reporting_id}`">
                  报送档案 #{{ cred.reporting_id }}
                </RouterLink>
                <span v-else class="cs-muted">未关联</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="empty-state">本会议尚未签发会签凭据，点击右上角「联防负责人签发会签凭据」。</p>
    </section>

    <!-- 单位权限与办理 -->
    <CsUnitBoard
      v-if="meeting"
      :meeting-id="meeting.id"
      :units="meeting.units"
      @changed="reload"
    />

    <!-- 电子签领请求 -->
    <section class="cs-panel" data-testid="cs-request-panel">
      <div class="cs-panel-head">
        <h3>电子签领请求与迟到回包</h3>
        <button class="btn" type="button" data-testid="cs-orphan-callback" @click="simulateMissingCallback">
          模拟「旧请求未落库」的回包
        </button>
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>请求编号</th><th>单位/送达代理</th><th>授权类型</th><th>落库</th>
              <th>状态</th><th>发出/回包时间</th><th>关联回执</th><th>对账操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="req in meeting?.sign_requests ?? []" :key="req.id"
                :data-testid="`cs-request-row-${req.id}`" :data-status="req.status">
              <td>{{ req.code }}<div class="cs-sub">{{ req.request_key }}</div></td>
              <td>{{ req.unit_name }}<div class="cs-sub">→ {{ req.agent_name }}</div></td>
              <td>{{ req.auth_kind === 'handover' ? '交接授权' : '会签授权' }}</td>
              <td>
                <span class="badge" :class="req.persisted ? 'ok' : 'warn'">
                  {{ req.persisted ? '已落库' : '未落库' }}
                </span>
              </td>
              <td><span class="badge" :class="requestBadgeClass(req.status)">{{ requestStatusLabel(req.status) }}</span></td>
              <td>{{ req.sent_at }}<div class="cs-sub" v-if="req.callback_at">回包：{{ req.callback_at }}</div></td>
              <td>
                <span v-if="req.receipt_id">回执 #{{ req.receipt_id }}</span>
                <span v-else class="cs-muted">—</span>
              </td>
              <td>
                <button
                  v-if="req.status === 'sent'"
                  class="link"
                  type="button"
                  :data-testid="`cs-callback-${req.id}`"
                  @click="settleCallback(req)"
                >
                  送达迟到回包并对账
                </button>
                <span v-else class="cs-muted">已结清</span>
              </td>
            </tr>
            <tr v-if="!(meeting?.sign_requests.length)">
              <td colspan="8" class="empty-state">暂无签领请求；可在上方单位行发出甲原代理的电子签领请求。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 会签回执 -->
    <section class="cs-panel" id="receipts" data-testid="cs-receipt-panel">
      <h3>会签回执（实际签认人与时间不可变）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>回执编号</th><th>单位/签收席</th><th>实际签认人</th><th>资格依据</th>
              <th>方式/纸件</th><th>签认时间</th><th>关联请求</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="receipt in meeting?.receipts ?? []" :key="receipt.id"
                :id="`receipt-${receipt.id}`"
                :data-testid="`cs-receipt-row-${receipt.id}`">
              <td><strong>{{ receipt.code }}</strong></td>
              <td>{{ receipt.unit_name }}<div class="cs-sub">{{ receipt.alias }} · {{ receipt.seat_name }}</div></td>
              <td><strong>{{ receipt.signer_name }}</strong></td>
              <td class="cs-qual-cell">{{ receipt.qualification }}</td>
              <td>{{ receipt.via === 'paper_handover' ? '纸件交接+电子补签' : '电子签认' }}
                <div class="cs-sub" v-if="receipt.paper_ref">{{ receipt.paper_ref }}</div>
              </td>
              <td>{{ receipt.signed_at }}</td>
              <td>{{ receipt.request_id ? `请求 #${receipt.request_id}` : '现场/直接签认' }}</td>
            </tr>
            <tr v-if="!(meeting?.receipts.length)">
              <td colspan="7" class="empty-state">暂无会签回执。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 审计事件 -->
    <section class="cs-panel" data-testid="cs-event-panel">
      <h3>办理审计轨迹（最近 12 条）</h3>
      <ul class="cs-event-list">
        <li v-for="event in recentEvents" :key="event.id" :data-testid="`cs-event-${event.id}`">
          <span class="cs-event-at">{{ event.at }}</span>
          <span class="badge muted">{{ event.type }}</span>
          <span>{{ event.actor }}</span>
          <span class="cs-sub">{{ eventSummary(event) }}</span>
        </li>
        <li v-if="!recentEvents.length" class="cs-muted">暂无事件。</li>
      </ul>
    </section>

    <!-- 签发凭据弹窗 -->
    <div v-if="issueOpen" class="modal-backdrop" data-testid="cs-issue-modal" @click.self="issueOpen = false">
      <form class="modal" @submit.prevent="submitIssue">
        <h3>联防负责人签发报送会签凭据</h3>
        <p class="cs-modal-context">会议：{{ meeting?.title }}（#{{ meetingId }}）。授权与凭据只对勾选的会议和单位生效。</p>
        <label class="create-field">
          <span>签发人（联防负责人）</span>
          <input v-model="issueForm.issued_by" data-testid="cs-issue-by" :placeholder="meeting?.leader" />
        </label>
        <label class="create-field">
          <span>收件员</span>
          <input v-model="issueForm.clerk" data-testid="cs-issue-clerk" placeholder="如：宁签收" />
        </label>
        <label class="create-field">
          <span>关联信息报送档案 id（可选）</span>
          <input v-model="issueForm.reporting_id" data-testid="cs-issue-reporting" placeholder="如：4" inputmode="numeric" />
        </label>
        <fieldset class="cs-unit-checks">
          <legend>指定会议和单位（签收席）</legend>
          <label v-for="unit in meeting?.units ?? []" :key="unit.unit_name" class="cs-check">
            <input type="checkbox" :value="unit.unit_name" v-model="issueForm.units" data-testid="cs-issue-unit-check" />
            <span>{{ unit.unit_name }}<span v-if="unit.alias">（{{ unit.alias }}）</span> · {{ unit.seat_name }}</span>
          </label>
        </fieldset>
        <p v-if="issueError" class="error-text" data-testid="cs-issue-error">{{ issueError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" data-testid="cs-issue-cancel" @click="issueOpen = false">取消</button>
          <button class="btn primary" type="submit" data-testid="cs-issue-submit" :disabled="issuing">
            {{ issuing ? '签发中…' : '签发凭据并交收件员' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import CsUnitBoard from '@/components/CsUnitBoard.vue'
import { csApi, type CsEntity, type CsState } from '@/api/countersign'

const state = ref<CsState | null>(null)
const meetingId = ref<number>(0)
const loading = ref(false)
const pageMessage = ref<{ type: 'ok' | 'err'; text: string } | null>(null)

const issueOpen = ref(false)
const issuing = ref(false)
const issueError = ref('')
const issueForm = ref<{ issued_by: string; clerk: string; reporting_id: string; units: string[] }>({
  issued_by: '',
  clerk: '',
  reporting_id: '',
  units: [],
})

const meeting = computed(() => state.value?.meetings.find((item) => item.id === meetingId.value) ?? null)

const recentEvents = computed<CsEntity[]>(() =>
  [...(state.value?.events ?? [])].sort((a, b) => Number(b.id) - Number(a.id)).slice(0, 12),
)

function flash(type: 'ok' | 'err', text: string) {
  pageMessage.value = { type, text }
  if (type === 'ok') {
    window.setTimeout(() => {
      if (pageMessage.value?.text === text) pageMessage.value = null
    }, 8000)
  }
}

async function reload() {
  loading.value = true
  try {
    state.value = await csApi.state()
    if (!meetingId.value && state.value.meetings.length) {
      meetingId.value = state.value.meetings[0].id
    }
  } catch (error) {
    flash('err', error instanceof Error ? error.message : '会签数据读取失败')
  } finally {
    loading.value = false
  }
}

function onMeetingChange() {
  pageMessage.value = null
}

function openIssue() {
  issueError.value = ''
  issueForm.value = {
    issued_by: meeting.value?.leader ?? '',
    clerk: '宁签收',
    reporting_id: meeting.value?.credentials?.find((c) => c.reporting_id)?.reporting_id ?? '4',
    units: (meeting.value?.units ?? []).map((u) => u.unit_name),
  }
  issueOpen.value = true
}

async function submitIssue() {
  issuing.value = true
  issueError.value = ''
  try {
    const result = await csApi.issueCredential({
      meeting_id: meetingId.value,
      issued_by: issueForm.value.issued_by.trim(),
      clerk: issueForm.value.clerk.trim(),
      reporting_id: issueForm.value.reporting_id ? Number(issueForm.value.reporting_id) : undefined,
      units: issueForm.value.units,
    })
    if (!result.ok) {
      issueError.value = result.message
      return
    }
    issueOpen.value = false
    flash('ok', result.message)
    await reload()
  } catch (error) {
    issueError.value = error instanceof Error ? error.message : '签发失败'
  } finally {
    issuing.value = false
  }
}

async function settleCallback(req: CsEntity) {
  try {
    const result = await csApi.callbackByRequestRef(req.code || req.id, {})
    flash(result.ok ? 'ok' : 'err', result.message)
    await reload()
  } catch (error) {
    flash('err', error instanceof Error ? error.message : '回包对账失败')
  }
}

async function simulateMissingCallback() {
  try {
    const result = await csApi.callbackByBody({
      meeting_id: meetingId.value,
      unit_name: meeting.value?.units[0]?.unit_name,
      request_key: `MISSING-REQUEST-${Date.now()}`,
    })
    flash(result.ok ? 'ok' : 'err', result.message)
  } catch (error) {
    flash('err', error instanceof Error ? error.message : '模拟回包失败')
  }
}

async function resetDemo() {
  if (!window.confirm('确定把跨境会签演练数据重置为任务叙事的初始状态？')) return
  try {
    const result = await csApi.resetDemo()
    flash(result.ok ? 'ok' : 'err', result.message)
    meetingId.value = 0
    await reload()
  } catch (error) {
    flash('err', error instanceof Error ? error.message : '重置失败')
  }
}

function requestStatusLabel(status: string): string {
  const map: Record<string, string> = {
    sent: '已发出待回包',
    delivered: '已送达',
    signed: '回包已结算',
    stale: '迟到回包已过期',
    cancelled: '已取消',
    orphan: '无落库请求',
  }
  return map[status] ?? status
}

function requestBadgeClass(status: string): string {
  if (status === 'signed') return 'ok'
  if (status === 'stale') return 'warn'
  if (status === 'sent') return 'brand'
  return 'muted'
}

function eventSummary(event: CsEntity): string {
  const detail = event.detail ?? {}
  return Object.entries(detail)
    .filter(([key]) => !['meeting_id', 'credential_id', 'request_id', 'receipt_id', 'authorization_id', 'material_id', 'reporting_id', 'existing_receipt_id', 'code', 'credential_code'].includes(key))
    .map(([key, value]) => `${key}=${String(value)}`)
    .join('；')
}

onMounted(reload)
</script>

<style scoped>
.cs-page h3 {
  font-size: 16px;
  margin: 0 0 10px;
}
.cs-banner {
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 13px;
  margin: 10px 0;
  border: 1px solid transparent;
}
.cs-banner.ok {
  background: #eef7f0;
  border-color: #bfe3c8;
  color: #166534;
}
.cs-banner.err {
  background: #fef3f2;
  border-color: #f3c2bd;
  color: #b42318;
}
.cs-meeting-bar {
  align-items: center;
  flex-wrap: wrap;
}
.cs-select {
  min-width: 320px;
  width: 100%;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  font: inherit;
  background: #fff;
}
.cs-meeting-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  flex: 1;
}
.cs-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  margin: 14px 0;
}
.cs-panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.cs-sub {
  font-size: 12px;
  color: var(--muted);
  margin-top: 2px;
  line-height: 1.5;
}
.cs-muted {
  color: #94a3b8;
}
.cs-cred-unit {
  font-size: 13px;
  line-height: 1.7;
}
.cs-qual-cell {
  max-width: 280px;
  font-size: 12px;
  color: #334155;
}
.badge {
  display: inline-block;
  font-size: 12px;
  line-height: 1.6;
  border-radius: 999px;
  padding: 0 8px;
  margin: 2px 4px 2px 0;
  border: 1px solid var(--border);
  background: #f8fafc;
  color: #475569;
  white-space: nowrap;
}
.badge.ok { background: #e7f5ec; border-color: #b7e0c4; color: #166534; }
.badge.brand { background: #e4f0ea; border-color: #b9d8c8; color: #175849; }
.badge.warn { background: #fdf3e3; border-color: #f0d9ac; color: #92600a; }
.badge.muted { background: #f1f5f9; color: #64748b; }
.cs-event-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
}
.cs-event-list li {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
  padding-bottom: 6px;
  border-bottom: 1px dashed #e5e7eb;
}
.cs-event-at {
  font-family: 'IBM Plex Mono', monospace;
  color: var(--muted);
  font-size: 12px;
}
.cs-modal-context {
  font-size: 13px;
  color: var(--muted);
  margin: 0 0 12px;
}
.cs-unit-checks {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  margin: 0 0 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.cs-unit-checks legend {
  font-size: 12px;
  color: var(--muted);
  padding: 0 6px;
}
.cs-check {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  font-size: 13px;
}
.cs-check input {
  margin-top: 3px;
}
</style>
