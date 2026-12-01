import { fetchJson, request } from './client'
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
  context: Record<string, string> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, ...context }),
  })
  return await response.json()
}

export type VerificationOption = {
  验收轮次: number
  验收类型: string
  验收日期: string
  办理人: string
  影像编号: string
  裁决: string
  说明: string
}

export type ReviewReceipt = {
  回执编号: string
  复核轮次: number
  整改单编号: number
  办理状态: string
  申请人?: string
  受理人?: string
  实地复核人?: string
  下一办理人?: string
  下一办理说明?: string
  撤回信号?: string
  前置回执?: string
  签回结论?: string
  生效标记?: string
  办理轨迹?: string[]
}

export type ReviewReceiptDetail = {
  rectify: EntryRow
  receipts: ReviewReceipt[]
  effective: ReviewReceipt | null
  pending: ReviewReceipt | null
  verification_options: VerificationOption[]
  evidence: EntryRow[]
}

export async function loadReviewReceipt(id: number): Promise<ReviewReceiptDetail> {
  return await fetchJson<ReviewReceiptDetail>(`/api/cross/rectify/${id}/review-receipt`)
}

export type SettlementRectify = {
  整改单编号: number
  登记编号: string
  复核状态: string
  生效复核编号: string
  结案结论: string
  下一办理人: string
  已受理复核: string[]
  生效复核: {
    回执编号: string
    办理状态: string
    签回人: string
    签回结论: string
    结案确认人: string
  } | null
  全部复核: { 回执编号: string; 办理状态: string; 撤回信号: string; 下一办理人: string }[]
  验收裁决: VerificationOption[]
  原验收: { 验收日期: string; 签署人: string; 影像: string }
  迟到补证: { 影像编号: string; 拍摄时间: string; 签署人: string; 证据状态: string }[]
}

export type SettlementStatus = {
  event: EntryRow
  事件编号: string
  结案结论: string
  结案依据: string
  下一办理人: string[]
  整改单: SettlementRectify[]
}

export async function loadPollutionSettlement(id: number): Promise<SettlementStatus> {
  return await fetchJson<SettlementStatus>(`/api/cross/pollution/${id}/settlement`)
}

export type PendingReceipt = ReviewReceipt & { 下一办理说明?: string }

export async function loadPendingReceipts(assignee?: string): Promise<{
  items: PendingReceipt[]
  total: number
  assignees: string[]
}> {
  const query = assignee ? `?assignee=${encodeURIComponent(assignee)}` : ''
  return await fetchJson(`/api/cross/review/pending${query}`)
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
