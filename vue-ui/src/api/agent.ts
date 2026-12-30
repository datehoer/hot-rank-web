const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')

export interface AgentSourceConfig {
  sources: string[]
  default_selected: string[]
  labels: Record<string, string>
}

export interface AgentStreamEvent {
  event: string
  data: Record<string, unknown>
}

export interface AgentMessagePayload {
  role: 'user'
  content: string
  platform: string[]
  timestamp: number
  session_id: string
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

// FastAPI returns a validation list or a structured detail. Never display its
// input field, which may contain the reader's question or the entire catalog.
export function agentErrorMessage(body: unknown, fallback: string, language: string): string {
  if (typeof body === 'string') return body.trim() || fallback
  if (!isRecord(body)) return fallback
  const en = language === 'en'
  const detail = Array.isArray(body.detail) ? body.detail[0] : body.detail
  if (isRecord(detail)) {
    const field = Array.isArray(detail.loc) ? detail.loc[1] : undefined
    if (field === 'platform' || detail.code === 'QUERY_SOURCE_NOT_ALLOWED') {
      const max = isRecord(detail.ctx) && detail.ctx.max_length
      if (detail.type === 'too_long' && typeof max === 'number') {
        return en
          ? `Select up to ${max} sources and try again.`
          : `一次最多查询 ${max} 个来源，请减少选择后重试。`
      }
      return en ? 'Check your selected sources and try again.' : '请重新选择查询来源后再试。'
    }
    if (field === 'content' && detail.type === 'string_too_long') {
      return en ? 'Shorten your question and try again.' : '问题太长，请缩短后重试。'
    }
  }
  const error = isRecord(body.data) ? body.data.error : undefined
  const messages = [
    body.message,
    body.msg,
    isRecord(detail) ? detail.message : detail,
    isRecord(detail) ? detail.msg : undefined,
    isRecord(error) ? error.message : undefined,
  ]
  for (const message of messages) {
    if (typeof message === 'string' && message.trim()) return message.trim()
  }
  return fallback
}

export const getAgentSourceConfig = async (): Promise<AgentSourceConfig> => {
  const response = await fetch(`${API_BASE_URL}/agent/config/sources`, {
    headers: { Accept: 'application/json' },
  })

  if (!response.ok) {
    throw new Error(`无法加载来源（HTTP ${response.status}）`)
  }

  return response.json()
}

const parseEventBlock = (block: string): AgentStreamEvent | null => {
  let event = 'message'
  const dataLines: string[] = []

  for (const line of block.split(/\r?\n/)) {
    if (line.startsWith('event:')) {
      event = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).trimStart())
    }
  }

  if (!dataLines.length) return null

  return {
    event,
    data: JSON.parse(dataLines.join('\n')),
  }
}

export const streamAgentMessage = async (
  sessionId: string,
  payload: AgentMessagePayload,
  signal: AbortSignal,
  onEvent: (event: AgentStreamEvent) => void,
  language = 'zh-CN',
): Promise<void> => {
  const response = await fetch(
    `${API_BASE_URL}/agent/sessions/${encodeURIComponent(sessionId)}/message`,
    {
      method: 'POST',
      headers: {
        Accept: 'text/event-stream',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
      signal,
    },
  )

  if (!response.ok) {
    const fallback =
      language === 'en'
        ? `Request failed (HTTP ${response.status}). Please try again.`
        : `请求失败（HTTP ${response.status}），请稍后重试。`
    const body: unknown = await response.json().catch(() => null)
    throw new Error(agentErrorMessage(body, fallback, language))
  }

  if (!response.body) {
    throw new Error('浏览器无法读取流式响应')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { value, done } = await reader.read()
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done })

    let boundary = buffer.search(/\r?\n\r?\n/)
    while (boundary !== -1) {
      const block = buffer.slice(0, boundary)
      const separator = buffer.slice(boundary).match(/^\r?\n\r?\n/)?.[0] || '\n\n'
      buffer = buffer.slice(boundary + separator.length)

      if (block.trim()) {
        const parsed = parseEventBlock(block)
        if (parsed) onEvent(parsed)
      }
      boundary = buffer.search(/\r?\n\r?\n/)
    }

    if (done) break
  }

  if (buffer.trim()) {
    const parsed = parseEventBlock(buffer)
    if (parsed) onEvent(parsed)
  }
}

export const cancelAgentRun = async (sessionId: string): Promise<void> => {
  await fetch(`${API_BASE_URL}/agent/sessions/${encodeURIComponent(sessionId)}/cancel`, {
    method: 'POST',
    headers: { Accept: 'application/json' },
  })
}
