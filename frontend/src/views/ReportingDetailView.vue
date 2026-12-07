<template>
  <section class="page rd-page" data-testid="reporting-detail-page">
    <header class="page-head">
      <div>
        <h2>信息报送 · 收件详情</h2>
        <p class="page-desc">
          收件员按联防负责人签发的报送会签凭据识别待签单位与签收席；
          会签回执关联本轮代理权限，可核对实际签认人及谁还能办理。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn" to="/data_reporting" data-testid="rd-back-list">返回信息报送列表</RouterLink>
        <RouterLink class="btn primary" to="/cross_border/countersign" data-testid="rd-goto-cs">前往联防会签页</RouterLink>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text rd-error" data-testid="rd-error">{{ errorMessage }}</p>
    <p v-if="message" class="cs-banner" :class="message.type" data-testid="rd-message">{{ message.text }}</p>

    <div v-if="entry" class="cs-panel" data-testid="rd-entry-panel">
      <h3>报送档案 #{{ entry.id }} <span class="badge">{{ entry.status }}</span></h3>
      <dl class="rd-fields">
        <template v-for="field in fields" :key="field">
          <dt>{{ field }}</dt>
          <dd data-testid="rd-field">{{ String(entry[field] ?? '—') }}</dd>
        </template>
      </dl>
    </div>

    <!-- 收件员办理 -->
    <section class="cs-panel" data-testid="rd-receive-panel">
      <h3>收件确认（以会签凭据识别待签单位与签收席）</h3>
      <div class="rd-receive-bar">
        <label class="filter-item">
          <span>收件员</span>
          <input v-model="clerk" data-testid="rd-clerk" placeholder="如：宁签收" />
        </label>
        <button class="btn primary" type="button" data-testid="rd-receive" :disabled="busy" @click="doReceive">
          {{ busy ? '办理中…' : '按会签凭据办理收件确认' }}
        </button>
        <span v-if="bundle?.credential" class="cs-muted">
          关联凭据 <strong>{{ bundle.credential.code }}</strong>（{{ bundle.credential.status }}）
        </span>
      </div>
      <div v-if="bundle?.credential?.receiving" class="rd-receiving" data-testid="rd-receiving">
        最近收件办理：{{ bundle.credential.receiving.clerk }} 于 {{ bundle.credential.receiving.received_at }}
        识别 {{ bundle.credential.receiving.identified_units.length }} 个单位/签收席。
      </div>

      <!-- 尚无凭据时，可为该报送档案签发/关联凭据 -->
      <div v-if="!bundle?.credential" class="rd-no-cred" data-testid="rd-no-credential">
        <p>该报送档案尚未关联会签凭据。选择本轮联防会议并由联防负责人签发凭据后，即可按凭据办理收件。</p>
        <div class="rd-receive-bar">
          <label class="filter-item">
            <span>联防会议</span>
            <select v-model.number="issueMeetingId" class="cs-select" data-testid="rd-issue-meeting">
              <option v-for="m in meetings" :key="m.id" :value="m.id">{{ m.code }} · {{ m.title }}</option>
            </select>
          </label>
          <button class="btn" type="button" data-testid="rd-issue-credential" :disabled="busy || !issueMeetingId" @click="issueForReporting">
            为此报送签发会签凭据
          </button>
        </div>
      </div>
    </section>

    <!-- 凭据与单位权限/回执 -->
    <template v-if="bundle?.credential">
      <section class="cs-panel" data-testid="rd-credential-panel">
        <h3>会签凭据 {{ bundle.credential.code }}</h3>
        <dl class="rd-fields">
          <dt>签发人</dt><dd>{{ bundle.credential.issued_by }}（{{ bundle.credential.issued_at }}）</dd>
          <dt>凭据状态</dt><dd>{{ bundle.credential.status }}</dd>
          <dt>指定单位/签收席</dt>
          <dd>
            <span v-for="u in bundle.credential.units" :key="u.unit_name" class="rd-unit-tag">
              {{ u.unit_name }}<span v-if="u.alias">（{{ u.alias }}）</span> · {{ u.seat_name }}
            </span>
          </dd>
        </dl>
      </section>

      <CsUnitBoard
        :meeting-id="bundle.meeting?.id ?? bundle.credential.meeting_id"
        :units="bundle.units"
        @changed="reloadBundle"
      />

      <section class="cs-panel" data-testid="rd-receipt-panel">
        <h3>本轮会签回执核对</h3>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>回执编号</th><th>单位</th><th>实际签认人</th><th>本轮代理资格</th>
                <th>签认时间</th><th>方式</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="receipt in bundle.receipts" :key="receipt.id"
                  :data-testid="`rd-receipt-row-${receipt.id}`">
                <td>{{ receipt.code }}</td>
                <td>{{ receipt.unit_name }}<div class="cs-sub">{{ receipt.alias }} · {{ receipt.seat_name }}</div></td>
                <td><strong>{{ receipt.signer_name }}</strong></td>
                <td class="cs-qual-cell">{{ receipt.qualification }}</td>
                <td>{{ receipt.signed_at }}</td>
                <td>{{ receipt.via === 'paper_handover' ? '纸件交接补签' : '线上签认' }}</td>
              </tr>
              <tr v-if="!bundle.receipts.length">
                <td colspan="6" class="empty-state">本轮尚无完成的会签回执。</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import CsUnitBoard from '@/components/CsUnitBoard.vue'
import { csApi, type CsBundle, type CsState } from '@/api/countersign'
import { getEntry } from '@/api/backend-service'
import { moduleMeta } from '@/data/modules'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ id: string }>()

const reportingId = Number(props.id)
const fields = moduleMeta('data_reporting').fields

const entry = ref<EntryRow | null>(null)
const bundle = ref<CsBundle | null>(null)
const meetings = ref<CsState['meetings']>([])
const clerk = ref('宁签收')
const issueMeetingId = ref<number>(0)
const busy = ref(false)
const errorMessage = ref('')
const message = ref<{ type: 'ok' | 'err'; text: string } | null>(null)

function flash(type: 'ok' | 'err', text: string) {
  message.value = { type, text }
}

async function loadEntry() {
  try {
    entry.value = await getEntry('data_reporting', reportingId)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '报送档案读取失败'
  }
}

async function reloadBundle() {
  bundle.value = await csApi.reportingBundle(reportingId)
  if (bundle.value.credential?.receiving?.clerk && !clerk.value) {
    clerk.value = bundle.value.credential.receiving.clerk
  }
}

async function loadMeetings() {
  const state = await csApi.state()
  meetings.value = state.meetings
  if (!issueMeetingId.value && meetings.value.length) {
    issueMeetingId.value = meetings.value[0].id
  }
}

async function doReceive() {
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await csApi.receiveReporting(reportingId, { clerk: clerk.value.trim() })
    flash(result.ok ? 'ok' : 'err', result.message)
    if (result.ok) {
      await reloadBundle()
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '收件确认失败'
  } finally {
    busy.value = false
  }
}

async function issueForReporting() {
  busy.value = true
  try {
    const result = await csApi.issueCredential({
      meeting_id: issueMeetingId.value,
      reporting_id: reportingId,
      clerk: clerk.value.trim(),
    })
    flash(result.ok ? 'ok' : 'err', result.message)
    if (result.ok) await reloadBundle()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '凭据签发失败'
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadEntry(), reloadBundle(), loadMeetings()])
  if (bundle.value?.credential?.receiving?.clerk) {
    clerk.value = bundle.value.credential.receiving.clerk
  }
})
</script>

<style scoped>
.rd-error {
  margin: 10px 0;
}
.cs-banner {
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 13px;
  margin: 10px 0;
  border: 1px solid transparent;
}
.cs-banner.ok { background: #eef7f0; border-color: #bfe3c8; color: #166534; }
.cs-banner.err { background: #fef3f2; border-color: #f3c2bd; color: #b42318; }
.cs-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  margin: 14px 0;
}
.cs-panel h3 {
  font-size: 16px;
  margin: 0 0 10px;
}
.rd-fields {
  display: grid;
  grid-template-columns: 150px 1fr;
  gap: 8px 14px;
  margin: 0;
}
.rd-fields dt {
  font-size: 12px;
  color: var(--muted);
}
.rd-fields dd {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
}
.rd-receive-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: flex-end;
}
.rd-receive-bar .filter-item {
  min-width: 220px;
}
.rd-receive-bar input,
.cs-select {
  width: 100%;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  font: inherit;
  background: #fff;
}
.rd-receiving {
  margin-top: 10px;
  font-size: 13px;
  color: #175849;
  background: #f1f7f4;
  border-radius: 6px;
  padding: 8px 10px;
}
.rd-no-cred {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px dashed var(--border);
  font-size: 13px;
}
.rd-unit-tag {
  display: inline-block;
  background: #eef4f1;
  border: 1px solid #cfe0d7;
  border-radius: 999px;
  padding: 2px 10px;
  margin: 2px 6px 2px 0;
  font-size: 12px;
}
.cs-sub {
  font-size: 12px;
  color: var(--muted);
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
  border: 1px solid var(--border);
  background: #f8fafc;
  color: #475569;
}
</style>
