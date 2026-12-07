<template>
  <section class="cs-board" data-testid="cs-unit-board">
    <div v-if="notice" class="cs-notice" :class="notice.type" data-testid="cs-action-message">
      {{ notice.text }}
    </div>

    <div class="table-scroll">
      <table class="data-table cs-unit-table">
        <thead>
          <tr>
            <th>指定单位 / 签收席</th>
            <th>现场纸件</th>
            <th>本轮代理权限</th>
            <th>实际签认人 / 签认时间</th>
            <th>会签回执</th>
            <th>办理状态</th>
            <th>办理操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="unit in units"
            :key="unit.unit_name"
            :data-testid="`cs-unit-${unitKey(unit)}`"
            :data-unit="unit.unit_name"
          >
            <td>
              <strong>{{ unit.unit_name }}</strong>
              <div class="cs-sub">
                <span v-if="unit.alias" class="cs-alias">{{ unit.alias }}</span>
                {{ unit.seat_name }}
              </div>
            </td>
            <td>
              <template v-if="unit.paper_signed || unit.paper_ref">
                <span class="badge warn">已携现场纸件</span>
                <div class="cs-sub">{{ unit.paper_ref }}</div>
                <div class="cs-sub">持有人：{{ unit.paper_holder || '—' }}</div>
              </template>
              <span v-else class="cs-muted">无纸件</span>
            </td>
            <td>
              <div v-if="unit.current_agent_name">
                <strong>{{ unit.current_agent_name }}</strong>
                <span class="badge" :class="authBadgeClass(unit.current_auth_kind)">{{ authKindLabel(unit.current_auth_kind) }}</span>
                <span class="badge" :class="unit.current_auth_status === 'active' ? 'ok' : 'muted'">
                  {{ unit.current_auth_status === 'active' ? '授权有效' : unit.current_auth_status }}
                </span>
                <div class="cs-sub">{{ unit.current_agent_label || '当前代表' }}</div>
              </div>
              <span v-else class="cs-muted">未登记授权</span>
              <details class="cs-auth-list">
                <summary>全部授权（{{ unit.authorizations.length }}）</summary>
                <ul>
                  <li v-for="auth in unit.authorizations" :key="auth.id">
                    {{ auth.agent_name }} · {{ authKindLabel(auth.auth_kind) }} ·
                    <span :class="auth.status === 'active' ? 'cs-ok' : 'cs-muted'">{{ auth.status }}</span>
                    <span v-if="auth.predecessor_name" class="cs-sub">（交接自 {{ auth.predecessor_name }}）</span>
                  </li>
                </ul>
              </details>
            </td>
            <td>
              <template v-if="unit.actual_signer">
                <strong class="cs-signer">{{ unit.actual_signer }}</strong>
                <div class="cs-sub" data-testid="cs-actual-signer">{{ unit.signed_at }}</div>
                <div class="cs-sub cs-qual">{{ unit.signer_qualification }}</div>
              </template>
              <span v-else class="cs-muted">尚未电子签认</span>
            </td>
            <td>
              <RouterLink
                v-if="unit.receipt"
                class="link"
                :to="receiptRoute(unit.receipt)"
                :data-testid="`cs-receipt-link-${unit.receipt.id}`"
              >
                {{ unit.receipt.code }}
              </RouterLink>
              <span v-else class="cs-muted">—</span>
            </td>
            <td>
              <span v-if="unit.receipt" class="badge ok">已签认（唯一有效）</span>
              <span v-else-if="unit.can_sign" class="badge brand">待签 · 当前代理可办</span>
              <span v-else class="badge warn">待授权/待处理</span>
              <div v-if="unit.pending_materials.length" class="cs-sub">
                未结清材料 {{ unit.pending_materials.length }} 份
              </div>
            </td>
            <td class="row-actions cs-actions">
              <button
                type="button"
                class="link"
                :data-testid="`cs-handover-${unitKey(unit)}`"
                @click="openModal('handover', unit)"
              >
                登记交接授权/切换代理
              </button>
              <button
                type="button"
                class="link"
                :data-testid="`cs-request-${unitKey(unit)}`"
                @click="openModal('request', unit)"
              >
                发出电子签领请求
              </button>
              <button
                type="button"
                class="link"
                :data-testid="`cs-sign-${unitKey(unit)}`"
                :disabled="!unit.can_sign"
                @click="openModal('sign', unit)"
              >
                代表签认
              </button>
              <button
                v-if="unit.current_auth_kind === 'handover' && !unit.receipt"
                type="button"
                class="link cs-handover-sign"
                :data-testid="`cs-handover-sign-${unitKey(unit)}`"
                :disabled="busy"
                @click="quickHandoverSign(unit)"
              >
                接任者交接补签
              </button>
              <div v-for="material in unit.pending_materials" :key="material.id" class="cs-material-action">
                <button
                  type="button"
                  class="link"
                  :data-testid="`cs-material-accept-${material.id}`"
                  :disabled="busy"
                  @click="acceptMaterial(material)"
                >
                  补签受理材料：{{ material.title }}
                </button>
              </div>
            </td>
          </tr>
          <tr v-if="!units.length">
            <td colspan="7" class="empty-state">该会议/报送档案暂未识别到会签单位与签收席</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 动作弹窗：交接授权 / 签领请求 / 代表签认 -->
    <div v-if="modal" class="modal-backdrop" data-testid="cs-action-modal" @click.self="closeModal">
      <form class="modal cs-modal" @submit.prevent="submitModal">
        <h3>{{ modalTitle }}</h3>
        <p class="cs-modal-context">
          会议 #{{ meetingId }} · 单位：{{ modal.unit.unit_name }}<span v-if="modal.unit.alias">（{{ modal.unit.alias }}）</span>
          · 签收席：{{ modal.unit.seat_name }}
        </p>

        <template v-if="modal.kind === 'handover'">
          <label class="create-field">
            <span>接任代表姓名 *</span>
            <input v-model="form.agent_name" data-testid="cs-field-agent_name" required placeholder="如：李接任" />
          </label>
          <label class="create-field">
            <span>代表说明（职务/标签）</span>
            <input v-model="form.agent_label" data-testid="cs-field-agent_label" placeholder="如：甲单位接任代表（交接授权）" />
          </label>
          <label class="create-field">
            <span>原代理（交接自）</span>
            <input v-model="form.predecessor_name" data-testid="cs-field-predecessor" />
          </label>
          <label class="create-field">
            <span>携原签纸件编号</span>
            <input v-model="form.paper_ref" data-testid="cs-field-paper_ref" placeholder="如：PAPER-A-2026Q4-01" />
          </label>
          <p class="cs-hint">登记后该单位当前代理切换为接任者；旧授权置为被取代，但其已办结回执的签认人与时间不变。</p>
        </template>

        <template v-else-if="modal.kind === 'request'">
          <label class="create-field">
            <span>请求送达的代表授权 *</span>
            <select v-model="form.auth_id" data-testid="cs-field-auth_id" class="cs-select" required>
              <option value="" disabled>请选择授权代表</option>
              <option v-for="auth in modal.unit.authorizations" :key="auth.id" :value="String(auth.id)">
                {{ auth.agent_name }}（{{ authKindLabel(auth.auth_kind) }} / {{ auth.status }}）
              </option>
            </select>
          </label>
          <label class="create-field">
            <span>关联同轮材料编号（可选）</span>
            <input v-model="form.material_ref" data-testid="cs-field-material_ref" />
          </label>
          <p class="cs-hint">请求会落库为电子签领请求；即使随后切换代理，迟到回包仍按原请求关联的原代理对账。</p>
        </template>

        <template v-else>
          <label class="create-field">
            <span>使用的代表授权 *</span>
            <select v-model="form.auth_id" data-testid="cs-field-sign-auth" class="cs-select" required>
              <option value="" disabled>请选择授权</option>
              <option v-for="auth in modal.unit.authorizations" :key="auth.id" :value="String(auth.id)">
                {{ auth.agent_name }}（{{ authKindLabel(auth.auth_kind) }} / {{ auth.status }}）
              </option>
            </select>
          </label>
          <label class="create-field">
            <span>签认时间（留空取当前时间）</span>
            <input v-model="form.signed_at" data-testid="cs-field-signed_at" placeholder="YYYY-MM-DD HH:MM:SS" />
          </label>
          <label class="create-field">
            <span>纸件编号（交接补签时填写）</span>
            <input v-model="form.paper_ref" data-testid="cs-field-sign-paper" />
          </label>
          <p class="cs-hint">每个会议单位本轮只保留一份有效电子确认；已签单位重复办理会被拒绝并回传原回执。</p>
        </template>

        <p v-if="modalError" class="error-text" data-testid="cs-modal-error">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" data-testid="cs-modal-cancel" @click="closeModal">取消</button>
          <button class="btn primary" type="submit" data-testid="cs-modal-submit" :disabled="busy">
            {{ busy ? '办理中…' : modalSubmitLabel }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { ref } from 'vue'

import { csApi, type CsEntity, type CsUnitView } from '@/api/countersign'

const props = defineProps<{
  meetingId: number | string
  units: CsUnitView[]
}>()

const emit = defineEmits<{
  (event: 'changed'): void
}>()

type ModalKind = 'handover' | 'request' | 'sign'
const modal = ref<{ kind: ModalKind; unit: CsUnitView } | null>(null)
const form = ref<Record<string, string>>({})
const modalError = ref('')
const busy = ref(false)
const notice = ref<{ type: 'ok' | 'err'; text: string } | null>(null)

function unitKey(unit: CsUnitView): string {
  return unit.alias || unit.unit_name
}

function authKindLabel(kind: unknown): string {
  if (kind === 'handover') return '交接授权'
  if (kind === 'primary') return '会签授权'
  return String(kind || '授权')
}

function authBadgeClass(kind: unknown): string {
  return kind === 'handover' ? 'brand' : 'ok'
}

function receiptRoute(receipt: CsEntity): string {
  // 回执本身在会签页/收件详情页内展示；这里回到会签页并带回执锚点。
  return `/cross_border/countersign#receipt-${receipt.id}`
}

function showNotice(type: 'ok' | 'err', text: string) {
  notice.value = { type, text }
  if (type === 'ok') {
    window.setTimeout(() => {
      if (notice.value?.text === text) notice.value = null
    }, 6000)
  }
}

const modalTitle = ref('')
const modalSubmitLabel = ref('确认办理')

const MODAL_TITLES: Record<ModalKind, string> = {
  handover: '登记单位交接授权（切换代理）',
  request: '发出电子签领请求',
  sign: '代表会签确认',
}
const MODAL_SUBMIT_LABELS: Record<ModalKind, string> = {
  handover: '登记交接授权并切换代理',
  request: '发出签领请求',
  sign: '提交会签认',
}

function openModal(kind: ModalKind, unit: CsUnitView) {
  modalError.value = ''
  modalTitle.value = MODAL_TITLES[kind]
  modalSubmitLabel.value = MODAL_SUBMIT_LABELS[kind]
  form.value = {}
  if (kind === 'handover') {
    form.value = {
      agent_name: '',
      agent_label: '',
      predecessor_name: unit.current_agent_name || '',
      paper_ref: unit.paper_ref || '',
    }
  } else if (kind === 'request') {
    const preferred = unit.current_authorization_id
      ?? unit.authorizations[unit.authorizations.length - 1]?.id
      ?? ''
    form.value = {
      auth_id: preferred ? String(preferred) : '',
      material_ref: unit.pending_materials[0]?.ref_code || '',
    }
  } else {
    const handover = unit.authorizations.find((a) => a.auth_kind === 'handover' && a.status === 'active')
    form.value = {
      auth_id: String(handover?.id ?? unit.current_authorization_id ?? ''),
      signed_at: '',
      paper_ref: unit.paper_ref || '',
    }
  }
  modal.value = { kind, unit }
}

function closeModal() {
  if (busy.value) return
  modal.value = null
  modalError.value = ''
}

async function submitModal() {
  if (!modal.value) return
  const { kind, unit } = modal.value
  busy.value = true
  modalError.value = ''
  try {
    if (kind === 'handover') {
      const result = await csApi.switchAgent({
        meeting_id: props.meetingId,
        unit_name: unit.unit_name,
        agent_name: form.value.agent_name.trim(),
        agent_label: form.value.agent_label.trim(),
        predecessor_name: form.value.predecessor_name.trim(),
        paper_ref: form.value.paper_ref.trim(),
      })
      if (!result.ok) {
        modalError.value = result.message
        return
      }
      showNotice('ok', result.message)
    } else if (kind === 'request') {
      const result = await csApi.sendSignRequest({
        meeting_id: props.meetingId,
        unit_name: unit.unit_name,
        authorization_id: Number(form.value.auth_id),
        material_ref: form.value.material_ref.trim(),
      })
      if (!result.ok) {
        modalError.value = result.message
        return
      }
      showNotice('ok', result.message)
    } else {
      const result = await csApi.sign({
        meeting_id: props.meetingId,
        unit_name: unit.unit_name,
        authorization_id: Number(form.value.auth_id),
        signed_at: form.value.signed_at.trim(),
        paper_ref: form.value.paper_ref.trim(),
      })
      if (!result.ok) {
        modalError.value = result.message
        return
      }
      showNotice('ok', result.message)
    }
    modal.value = null
    emit('changed')
  } catch (error) {
    modalError.value = error instanceof Error ? error.message : '办理失败'
  } finally {
    busy.value = false
  }
}

async function quickHandoverSign(unit: CsUnitView) {
  busy.value = true
  try {
    const result = await csApi.sign({
      meeting_id: props.meetingId,
      unit_name: unit.unit_name,
      mode: 'handover',
    })
    showNotice(result.ok ? 'ok' : 'err', result.message)
    if (result.ok) emit('changed')
  } catch (error) {
    showNotice('err', error instanceof Error ? error.message : '交接补签失败')
  } finally {
    busy.value = false
  }
}

async function acceptMaterial(material: CsEntity) {
  busy.value = true
  try {
    const result = await csApi.acceptMaterial(material.id, {})
    showNotice(result.ok ? 'ok' : 'err', result.message)
    if (result.ok) emit('changed')
  } catch (error) {
    showNotice('err', error instanceof Error ? error.message : '材料补签受理失败')
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.cs-board {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  margin: 14px 0;
}
.cs-notice {
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 13px;
  margin-bottom: 10px;
  border: 1px solid transparent;
}
.cs-notice.ok {
  background: #eef7f0;
  border-color: #bfe3c8;
  color: #166534;
}
.cs-notice.err {
  background: #fef3f2;
  border-color: #f3c2bd;
  color: #b42318;
}
.cs-sub {
  font-size: 12px;
  color: var(--muted);
  margin-top: 2px;
  line-height: 1.5;
}
.cs-qual {
  max-width: 260px;
}
.cs-alias {
  display: inline-block;
  background: #e7f0ec;
  color: #175849;
  border-radius: 4px;
  padding: 0 6px;
  margin-right: 6px;
  font-size: 12px;
}
.cs-muted {
  color: #94a3b8;
  font-size: 13px;
}
.cs-ok {
  color: #166534;
}
.cs-signer {
  color: #173c32;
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
.badge.ok {
  background: #e7f5ec;
  border-color: #b7e0c4;
  color: #166534;
}
.badge.brand {
  background: #e4f0ea;
  border-color: #b9d8c8;
  color: #175849;
}
.badge.warn {
  background: #fdf3e3;
  border-color: #f0d9ac;
  color: #92600a;
}
.badge.muted {
  background: #f1f5f9;
  color: #64748b;
}
.cs-auth-list {
  margin-top: 6px;
  font-size: 12px;
  color: var(--muted);
}
.cs-auth-list ul {
  margin: 4px 0 0;
  padding-left: 18px;
}
.cs-actions {
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  min-width: 190px;
}
.cs-material-action {
  max-width: 240px;
}
.cs-handover-sign {
  font-weight: 700;
}
.cs-modal {
  width: min(620px, 100%);
}
.cs-modal-context {
  font-size: 13px;
  color: var(--muted);
  margin: 0 0 12px;
}
.cs-select {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  font: inherit;
  background: #fff;
}
.cs-hint {
  font-size: 12px;
  color: var(--muted);
  background: #f6f8f7;
  border-radius: 6px;
  padding: 8px 10px;
  line-height: 1.6;
}
</style>
