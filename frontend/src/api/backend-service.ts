import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ---- 告警接续查询单专属流程 ---------------------------------------------

export type LocateResult = {
  worker: string
  task: string
  interval: [string, string]
  is_orphan: boolean
  recovered: boolean
  trigger_heartbeat: EntryRow | null
  heartbeats: EntryRow[]
}

export type DispatchableItem = {
  查询单号: string
  执行器编号: string
  孤立任务: string
  通知编号: string
  仍可派人: boolean
}

async function postJson(path: string, body: Record<string, unknown>): Promise<ActionResult> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return await response.json()
}

export async function locateOrphan(
  worker: string,
  task: string,
  start: string,
  end: string,
): Promise<LocateResult> {
  const query = new URLSearchParams({ worker, task, start, end })
  const response = await request(`/api/handoff/locate?${query}`)
  if (!response.ok) throw new Error('孤立任务定位失败')
  return await response.json()
}

export function createHandoff(
  worker: string,
  task: string,
  start: string,
  end: string,
  owner = '',
): Promise<ActionResult> {
  return postJson('/api/handoff/query', { worker, task, start, end, owner })
}

export function issueHandoffNotification(handoffId: number, receiver: string): Promise<ActionResult> {
  return postJson(`/api/handoff/${handoffId}/notify`, { receiver })
}

export function syncHandoffRecovery(
  handoffId: number,
  task: string,
  recoveryTime: string,
): Promise<ActionResult> {
  return postJson(`/api/handoff/${handoffId}/recovery`, { task, recovery_time: recoveryTime })
}

export function submitNotifyReceipt(notifyId: number, accepted: boolean): Promise<ActionResult> {
  return postJson(`/api/notify/${notifyId}/receipt`, { accepted })
}

export async function loadDispatchable(worker = ''): Promise<DispatchableItem[]> {
  const query = new URLSearchParams()
  if (worker) query.set('worker', worker)
  const response = await request(`/api/handoff/dispatchable?${query}`)
  if (!response.ok) throw new Error('可派人任务读取失败')
  const result = await response.json()
  return result.items as DispatchableItem[]
}
