<template>
  <section class="handoff-flow" data-testid="handoff-workflow">
    <h3 class="flow-title">孤立任务接续作业台</h3>
    <p class="flow-hint">
      按执行器、任务与区间定位仍未恢复的孤立任务；同一轮异常只发一份有效通知，恢复后禁止二次派人。
    </p>

    <form class="flow-form" @submit.prevent="onLocate">
      <label class="flow-field">
        <span>执行器编号</span>
        <input v-model.trim="criteria.worker" data-testid="flow-worker" placeholder="如 W1" required />
      </label>
      <label class="flow-field">
        <span>孤立任务</span>
        <input v-model.trim="criteria.task" data-testid="flow-task" placeholder="如 T2" required />
      </label>
      <label class="flow-field">
        <span>区间起</span>
        <input v-model="criteria.start" data-testid="flow-start" placeholder="2026-12-04 09:50" required />
      </label>
      <label class="flow-field">
        <span>区间止</span>
        <input v-model="criteria.end" data-testid="flow-end" placeholder="2026-12-04 10:30" required />
      </label>
      <label class="flow-field">
        <span>负责人</span>
        <input v-model.trim="criteria.owner" data-testid="flow-owner" placeholder="值班员" />
      </label>
      <div class="flow-buttons">
        <button class="btn" data-testid="flow-locate" type="submit">定位孤立任务</button>
        <button class="btn primary" data-testid="flow-query" type="button" :disabled="busy" @click="onCreateHandoff">
          发起接续查询
        </button>
      </div>
    </form>

    <p v-if="flowMessage" class="flow-message" :class="{ error: flowError }" data-testid="flow-message">
      {{ flowMessage }}
    </p>

    <div v-if="located" class="locate-card" data-testid="locate-card">
      <header>
        <strong>定位依据</strong>
        <span :class="['locate-flag', located.is_orphan ? 'bad' : 'ok']">
          {{ located.recovered ? '已恢复' : located.is_orphan ? '孤立待接手' : '无异常依据' }}
        </span>
      </header>
      <p v-if="located.trigger_heartbeat" class="locate-trigger">
        触发心跳：
        <code>{{ located.trigger_heartbeat['心跳编号'] }}</code>
        时间 {{ located.trigger_heartbeat['心跳时间'] }}（{{ located.trigger_heartbeat['心跳分钟'] }}）
      </p>
      <p v-else class="locate-trigger muted">区间内未命中异常心跳，不能发起接续查询。</p>
      <ul class="hb-list">
        <li v-for="hb in located.heartbeats" :key="String(hb.id)">
          <code>{{ hb['心跳编号'] }}</code>
          {{ hb['心跳时间'] }} · {{ hb['心跳结果'] }}
        </li>
      </ul>
    </div>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th>查询单号</th>
          <th>执行器/任务</th>
          <th>触发心跳</th>
          <th>通知编号</th>
          <th>办理状态</th>
          <th>接续操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in handoffs" :key="String(row.id)" :data-status="String(row.办理状态)">
          <td>{{ row['查询单号'] }}</td>
          <td>{{ row['执行器编号'] }} / {{ row['孤立任务'] }}</td>
          <td><code>{{ row['触发心跳编号'] }}</code></td>
          <td>{{ row['通知编号'] || '—' }}</td>
          <td>{{ row['办理状态'] }}</td>
          <td class="row-actions">
            <template v-if="row['办理状态'] !== '已恢复关闭'">
              <button class="link" type="button" :data-testid="`flow-notify-${row.id}`" @click="onNotify(row)">
                发接手通知
              </button>
              <button class="link" type="button" :data-testid="`flow-recover-${row.id}`" @click="onRecover(row)">
                同步恢复
              </button>
            </template>
            <span v-else class="muted">已停止派人</span>
          </td>
        </tr>
        <tr v-if="!handoffs.length">
          <td colspan="6" class="empty-state">暂无接续单据，先在上方定位孤立任务并发起查询。</td>
        </tr>
      </tbody>
    </table></div>

    <h4 class="sub-title">已发通知与实际领取</h4>
    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th>通知编号</th>
          <th>执行器/任务</th>
          <th>接手人</th>
          <th>通知状态</th>
          <th>领取结果</th>
          <th>回执补送</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="note in notifications" :key="String(note.id)">
          <td><code>{{ note['通知编号'] }}</code></td>
          <td>{{ note['执行器编号'] }} / {{ note['孤立任务'] }}</td>
          <td>{{ note['接手人'] }}</td>
          <td>{{ note['通知状态'] }}</td>
          <td>{{ note['领取结果'] }}</td>
          <td class="row-actions">
            <button
              v-if="note['领取结果'] === '待回执'"
              class="link"
              type="button"
              :data-testid="`flow-accept-${note.id}`"
              @click="onReceipt(note, true)"
            >
              登记接受
            </button>
            <button
              v-if="note['领取结果'] === '待回执'"
              class="link"
              type="button"
              :data-testid="`flow-reject-${note.id}`"
              @click="onReceipt(note, false)"
            >
              登记拒绝
            </button>
            <span v-else class="muted">已回执</span>
          </td>
        </tr>
        <tr v-if="!notifications.length">
          <td colspan="6" class="empty-state">尚未发出接手通知。</td>
        </tr>
      </tbody>
    </table></div>

    <h4 class="sub-title">仍可派人的任务（对照原通知号）</h4>
    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th>查询单号</th>
          <th>执行器/任务</th>
          <th>原通知编号</th>
          <th>是否仍可派人</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in dispatchable" :key="item.查询单号">
          <td>{{ item.查询单号 }}</td>
          <td>{{ item.执行器编号 }} / {{ item.孤立任务 }}</td>
          <td>{{ item.通知编号 || '—' }}</td>
          <td>
            <span :class="['locate-flag', item.仍可派人 ? 'bad' : 'ok']">
              {{ item.仍可派人 ? '可派人' : '已有人接手' }}
            </span>
          </td>
        </tr>
        <tr v-if="!dispatchable.length">
          <td colspan="4" class="empty-state">没有待派人任务。</td>
        </tr>
      </tbody>
    </table></div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  createHandoff,
  issueHandoffNotification,
  listEntries,
  loadDispatchable,
  locateOrphan,
  submitNotifyReceipt,
  syncHandoffRecovery,
} from '@/api/backend-service'
import type { DispatchableItem, LocateResult } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const criteria = ref({ worker: '', task: '', start: '', end: '', owner: '' })
const located = ref<LocateResult | null>(null)
const handoffs = ref<EntryRow[]>([])
const notifications = ref<EntryRow[]>([])
const dispatchable = ref<DispatchableItem[]>([])
const busy = ref(false)
const flowMessage = ref('')
const flowError = ref(false)

function flash(message: string, error = false) {
  flowMessage.value = message
  flowError.value = error
}

async function refresh() {
  const [handoffPage, notifyPage, dispatch] = await Promise.all([
    listEntries('handoff'),
    listEntries('notify'),
    loadDispatchable(),
  ])
  handoffs.value = handoffPage.items
  notifications.value = notifyPage.items
  dispatchable.value = dispatch
}

async function onLocate() {
  flowError.value = false
  try {
    located.value = await locateOrphan(
      criteria.value.worker,
      criteria.value.task,
      criteria.value.start,
      criteria.value.end,
    )
    flash(
      located.value.is_orphan
        ? '已定位孤立任务，可发起接续查询'
        : located.value.recovered
          ? '该任务已恢复，不能再触发通知'
          : '区间内没有异常心跳依据',
      !located.value.is_orphan,
    )
  } catch (error) {
    flash(error instanceof Error ? error.message : '定位失败', true)
  }
}

async function onCreateHandoff() {
  busy.value = true
  try {
    const result = await createHandoff(
      criteria.value.worker,
      criteria.value.task,
      criteria.value.start,
      criteria.value.end,
      criteria.value.owner,
    )
    flash(result.message, !result.ok)
    if (result.ok) await refresh()
  } finally {
    busy.value = false
  }
}

async function onNotify(row: EntryRow) {
  const receiver = window.prompt(`请输入接手人（${String(row['执行器编号'])} / ${String(row['孤立任务'])}）`)
  if (!receiver) return
  const result = await issueHandoffNotification(Number(row.id), receiver)
  flash(result.message, !result.ok)
  if (result.ok) await refresh()
}

async function onRecover(row: EntryRow) {
  const recoveryTime = window.prompt('请输入恢复心跳时间', new Date().toISOString().slice(0, 16).replace('T', ' '))
  if (!recoveryTime) return
  const result = await syncHandoffRecovery(Number(row.id), String(row['孤立任务']), recoveryTime)
  flash(result.message, !result.ok)
  if (result.ok) await refresh()
}

async function onReceipt(note: EntryRow, accepted: boolean) {
  const result = await submitNotifyReceipt(Number(note.id), accepted)
  flash(result.message, !result.ok)
  if (result.ok) await refresh()
}

onMounted(refresh)
</script>
