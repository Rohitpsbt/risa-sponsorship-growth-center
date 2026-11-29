export type Step = { tool: string; args: Record<string, unknown>; result?: unknown; ms?: number; done?: boolean }
export type Span = {
  start: number; end: number; text: string; kind: 'traced' | 'derived' | 'untraced' | 'trivial'
  source: { tool?: string; path?: string; label: string; as_of?: string; value?: number } | null
}
export type Badge = { level: 'grounded' | 'judgement' | 'warn' | 'limit' | 'none'; label: string; detail: string }
export type Chart = {
  kind: 'bar' | 'funnel' | 'line' | 'progress'; title: string; x?: string
  series?: { key: string; label: string }[]; data: Record<string, any>[]; as_of?: string
}
export type Proposal = {
  type?: 'task' | 'campaign_change' | 'deal_update'; [k: string]: any
  title: string; owner_name?: string; due_date?: string; linked_entity?: string; rationale?: string
  status: 'pending' | 'confirmed' | 'dismissed'; task_id?: number
}
export type Payload = {
  kind?: 'answer' | 'rate_limited'
  steps?: Step[]; model?: string; data_version?: string; as_of?: string; question?: string
  provenance?: Span[]; badge?: Badge; charts?: Chart[]; followups?: string[]; proposals?: Proposal[]
  changes?: { label: string; old: number; new: number }[]; rerun_of?: number
  wait?: number; daily?: boolean; feedback?: number
}
export type Msg = {
  id?: number; role: 'user' | 'assistant'; content: string; payload: Payload
  live?: { steps: Step[]; thinking: boolean }; error?: boolean; localKey: string
}
export type Conversation = { id: string; title: string; updated_at: string }
export type Evidence = { state: 'open' | 'partial' | 'resolved' | 'info'; text: string } | null
export type Task = { task_id: number; title: string; owner_name?: string; due_date?: string; linked_entity?: string
  rationale?: string; status: 'todo' | 'in_progress' | 'done'; created_at: string; suggestion_key?: string; kind?: string
  entity_ids?: string[]; priority?: string; evidence?: Evidence; overdue?: boolean; due_soon?: boolean }
export type Suggestion = { key: string; kind: string; severity: 'high' | 'medium' | 'low'; impact: number; title: string
  detail: string; ask: string; owner?: string; scope: 'team' | 'owner'; entity_ids: string[]
  task: { title: string; owner_name?: string; due_date?: string; linked_entity?: string; rationale?: string } }
export type Meta = { data_version: string; as_of_min: string; as_of_max: string; default_as_of: string
  owners: string[]; api_keys: number; models: string[]; event: Record<string, string> }

/** Throws an Error whose message is the server's plain-language `detail` when there is one. */
const j = async <T,>(r: Response): Promise<T> => {
  if (!r.ok) {
    const t = await r.text()
    let msg = `${r.status} ${t}`
    try { const d = JSON.parse(t).detail; if (typeof d === 'string') msg = d } catch { /* not JSON */ }
    throw new Error(msg)
  }
  return r.json()
}
const send = (method: string, url: string, body?: unknown) =>
  fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })

export type Dash = any // dashboard payload (see app/analytics.py dashboard())

export type Deal = { opportunity_id: string; brand: string; brand_id: string; stage: string; proposed_value_inr: number
  confirmed_value_inr: number; owner: string; originating_campaign: string; campaign_id?: string; support_type: string
  stage_since: string; days_in_stage: number; stalled: boolean; open_tasks: number
  cash?: { state: string; collected_inr?: number; po_date?: string; due_date?: string; overdue?: boolean; simulated?: boolean } }

export const api = {
  deals: (asOf: string, owner: string) => fetch(`/api/deals?as_of=${asOf}&owner=${encodeURIComponent(owner)}`).then(j<any>),
  moveDeal: (id: string, body: { stage: string; effective_date: string; confirmed_value?: number; reason?: string; actor?: string }) =>
    send('POST', `/api/deals/${id}/move`, body).then(j<any>),
  patchDeal: (id: string, body: { effective_date: string; proposed_value?: number; owner_name?: string; actor?: string }) =>
    send('PATCH', `/api/deals/${id}`, body).then(j<any>),
  undoDeal: (id: string) => send('POST', `/api/deals/${id}/undo`).then(j<any>),
  dealTimeline: (id: string) => fetch(`/api/deals/${id}/timeline`).then(j<any>),
  createDeal: (body: { brand_id: string; campaign_id: string; proposed_value: number; effective_date: string; support_type: string; actor?: string }) =>
    send('POST', '/api/deals', body).then(j<any>),
  brands: (q: string) => fetch(`/api/brands?q=${encodeURIComponent(q)}`).then(j<any[]>),
  recordCollection: (id: string, body: { status: string; event_date: string; amount_inr?: number; due_date?: string; note?: string; actor?: string }) =>
    send('POST', `/api/deals/${id}/collections`, body).then(j<any>),
  demoWorkspace: () => fetch('/api/data/demo-workspace').then(j<any>),
  loadDemoWorkspace: () => send('POST', '/api/data/demo-workspace').then(j<any>),
  removeDemoWorkspace: () => send('DELETE', '/api/data/demo-workspace').then(j<any>),
  loadSampleCollections: () => send('POST', '/api/data/sample-collections').then(j<any>),
  clearSampleCollections: () => send('DELETE', '/api/data/sample-collections').then(j<any>),
  campaigns: (asOf: string, owner: string) => fetch(`/api/campaigns?as_of=${asOf}&owner=${encodeURIComponent(owner)}`).then(j<any>),
  createCampaign: (body: any) => send('POST', '/api/campaigns', body).then(j<any>),
  patchCampaign: (id: string, body: any) => send('PATCH', `/api/campaigns/${id}`, body).then(j<any>),
  decide: (id: string, body: any) => send('POST', `/api/campaigns/${id}/decisions`, body).then(j<any>),
  executeProposal: (mid: number, idx: number, body: { as_of: string; actor?: string; overrides?: any }) =>
    send('POST', `/api/messages/${mid}/proposals/${idx}/execute`, body).then(j<any>),
  activeDataset: () => fetch('/api/data/active').then(j<any>),
  uploadDataset: (file: File) => { const f = new FormData(); f.append('file', file); return fetch('/api/data/upload', { method: 'POST', body: f }).then(j<any>) },
  applyDataset: (id: number, keepManagement: boolean) => send('POST', `/api/data/upload/${id}/apply?keep_management=${keepManagement}`).then(j<any>),
  restoreOriginal: () => send('POST', '/api/data/restore-original').then(j<any>),
  resetData: (full: boolean) => send('POST', `/api/data/reset?full=${full}`).then(j<any>),
  home: (asOf: string, owner: string) => fetch(`/api/home?as_of=${asOf}&owner=${encodeURIComponent(owner)}`).then(j<any>),
  today: (asOf: string, owner: string) => fetch(`/api/today?as_of=${asOf}&owner=${encodeURIComponent(owner)}`).then(j<any>),
  actions: (asOf: string, owner: string) => fetch(`/api/actions?as_of=${asOf}&owner=${encodeURIComponent(owner)}`).then(j<any>),
  suggestion: (key: string, verb: 'accept' | 'snooze' | 'dismiss' | 'restore', asOf: string, extra: { reason?: string; overrides?: any } = {}) =>
    fetch(`/api/suggestions/${encodeURIComponent(key)}/${verb}`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ as_of: asOf, ...extra }) }).then(j<any>),
  patchTask: (id: number, fields: Partial<Task>) =>
    fetch(`/api/tasks/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(fields) }).then(j),
  deleteTask: (id: number) => fetch(`/api/tasks/${id}`, { method: 'DELETE' }).then(j),
  dashboard: (asOf: string) => fetch(`/api/dashboard?as_of=${asOf}`).then(j<Dash>),
  campaign: (id: string, asOf: string) => fetch(`/api/campaigns/${id}?as_of=${asOf}`).then(j<any>),
  meta: () => fetch('/api/meta').then(j<Meta>),
  version: () => fetch('/api/data/version').then(j<{ data_version: string }>),
  conversations: () => fetch('/api/conversations').then(j<Conversation[]>),
  conversation: (id: string) => fetch(`/api/conversations/${id}`).then(j<{ id: string; messages: any[] }>),
  deleteConversation: (id: string) => fetch(`/api/conversations/${id}`, { method: 'DELETE' }).then(j),
  tasks: () => fetch('/api/tasks').then(j<Task[]>),
  createTask: (t: Partial<Proposal> & { message_id?: number; proposal_index?: number }) =>
    fetch('/api/tasks', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(t) })
      .then(j<{ task_id: number }>),
  dismissProposal: (mid: number, idx: number) =>
    fetch(`/api/messages/${mid}/proposals/${idx}/dismiss`, { method: 'POST' }).then(j),
  feedback: (mid: number, rating: number) =>
    fetch(`/api/messages/${mid}/feedback`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ rating }) }).then(j),
}

/** POST /api/chat and call onEvent for each server-sent event. */
export async function streamChat(
  body: { message: string; conversation_id?: string | null; as_of: string; rerun_of?: number },
  onEvent: (e: any) => void,
) {
  const r = await fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  if (!r.ok || !r.body) throw new Error(`Chat request failed (${r.status})`)
  const reader = r.body.getReader()
  const dec = new TextDecoder()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += dec.decode(value, { stream: true })
    let i
    while ((i = buf.indexOf('\n\n')) >= 0) {
      const chunk = buf.slice(0, i)
      buf = buf.slice(i + 2)
      if (chunk.startsWith('data: ')) onEvent(JSON.parse(chunk.slice(6)))
    }
  }
}

export const TOOL_LABELS: Record<string, string> = {
  get_funnel: 'Read the sponsor funnel',
  get_campaign_health: 'Applied the scale / change / stop rules',
  get_projection: 'Projected the result at event day',
  get_alerts: 'Checked what needs attention',
  get_budget_summary: 'Read the assumed budgets',
  get_funnel_steps: 'Measured step-by-step conversion',
  get_tasks_status: 'Checked the task board',
  get_cash_status: 'Checked cash collection',
  get_campaign_detail: 'Opened the campaign workspace',
  get_recent_changes: 'Read recent changes',
  propose_campaign_change: 'Drafted a campaign change',
  propose_deal_update: 'Drafted a deal update',
  get_campaign_performance: 'Compared campaign performance',
  get_targets_vs_actuals: 'Checked targets vs actuals',
  get_pipeline: 'Scanned the deal pipeline',
  get_owner_performance: 'Compared team owners',
  get_trend: 'Built a weekly trend',
  get_brand_detail: 'Opened the brand record',
  resolve_entity: 'Looked up a name',
  run_readonly_sql: 'Ran a custom query',
  data_limits: 'Checked what the data does not contain',
  list_tasks: 'Read the task list',
  propose_task: 'Drafted a task',
}

export const inr = (v: number) =>
  v >= 1e7 ? `₹${(v / 1e7).toFixed(2)} Cr` : v >= 1e5 ? `₹${(v / 1e5).toFixed(1)} L` : `₹${v.toLocaleString('en-IN')}`
