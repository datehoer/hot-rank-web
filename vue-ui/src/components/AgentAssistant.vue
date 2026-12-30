<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  ArrowLeftIcon,
  ArrowPathIcon,
  CheckIcon,
  ChevronDownIcon,
  HandThumbDownIcon,
  HandThumbUpIcon,
  MagnifyingGlassIcon,
  PaperAirplaneIcon,
  PlusIcon,
  RocketLaunchIcon,
  StopIcon,
  XMarkIcon,
} from '@heroicons/vue/24/outline'
import {
  agentErrorMessage,
  cancelAgentRun,
  getAgentSourceConfig,
  streamAgentMessage,
  type AgentStreamEvent,
} from '@/api/agent'
import {
  parseCitation,
  renderCitedAnswer,
  safeExternalUrl,
  type Citation,
} from '@/utils/safeAgentContent'
import { lengthBucket, trackAgentEvent } from '@/utils/agentAnalytics'

interface TopicContext {
  title: string
  source: string
  rank: number
  url?: string
}

interface ConversationTurn {
  id: string
  question: string
  answer: string
  askedAt: Date
  citations: Citation[]
  executionItems: ExecutionItem[]
  executionExpanded: boolean
  error?: string
  errorCode?: string
  warning?: string
  incomplete?: boolean
  rating?: 'up' | 'down'
}

interface ProcessStep {
  stage: string
  label: string
}

interface ExecutionItem {
  kind: 'reasoning' | 'tool'
  id: string
  label: string
  text?: string
  detail?: string
  summary?: string
  status: 'running' | 'completed' | 'failed' | 'skipped'
  durationMs?: number
}

type AgentStage =
  | 'idle'
  | 'connecting'
  | 'planning'
  | 'searching'
  | 'fetching'
  | 'comparing'
  | 'generating'
  | 'completed'
  | 'stopped'
  | 'error'

const { t, locale } = useI18n()
const language = computed(() => (locale.value === 'en' ? 'en' : 'zh-CN'))
const ui = (zh: string, en: string) => (language.value === 'en' ? en : zh)
const dailyQuestion = computed(() =>
  ui('今天有哪些值得关注的热点？', 'What’s worth following today?'),
)
const compareQuestion = computed(() =>
  ui('对比一下今天不同平台的热门话题', 'Compare today’s trending topics across platforms.'),
)
const props = defineProps<{ editorial?: boolean }>()
const snowQuestion = computed(() =>
  ui('今天各个平台都在聊哪些冰雪话题？', 'What winter sports and snow stories are trending today?'),
)
const topicExample = computed(() =>
  ui('从「冰雪热解锁新玩法」开始提问', 'Ask about “New ways to enjoy the snow”'),
)
const milestones = computed(() => [
  { stage: 'planning', label: ui('理解问题', 'Understand the question') },
  { stage: 'searching', label: ui('检索相关热点', 'Find related stories') },
  { stage: 'fetching', label: ui('读取新闻来源', 'Read news sources') },
  { stage: 'comparing', label: ui('比较不同报道', 'Compare coverage') },
  { stage: 'generating', label: ui('生成回答', 'Write an answer') },
])
const currentStep = computed(() => milestones.value.findIndex((step) => step.stage === stage.value))
const allSelected = computed(
  () => sources.value.length > 0 && selectedSources.value.length === sources.value.length,
)
const readerSources = computed(() => {
  if (!sources.value.length || language.value === 'en') return sourceSummary.value
  return allSelected.value
    ? `全部来源  ${sources.value.length}`
    : `已选  ${selectedSources.value.length} / ${sources.value.length}`
})

function suggestStory() {
  topicContext.value = {
    title: ui('冰雪热解锁新玩法', 'New ways to enjoy the snow'),
    source: '抖音热搜',
    rank: 3,
  }
  pickSuggestion('snow_story', snowQuestion.value)
}
async function askSuggestion() {
  pickSuggestion('snow_topics', snowQuestion.value)
  if (canSend.value) await send()
  else if (!loadingSources.value) await toggleSourcePicker()
}
function showAllSources() {
  if (allSelected.value) selectedSources.value = []
  else selectAllSources()
}
function finishSelection() {
  closeSourcePicker()
  sourceButtonElement.value?.focus({ preventScroll: true })
}
function readSummary(turn: ConversationTurn) {
  const count = new Set(turn.citations.map((item) => item.platform || item.source_id)).size
  if (!count) return executionSummary(turn)
  return ui(`已引用 ${count} 个来源`, `Cited ${count} ${count === 1 ? 'source' : 'sources'}`)
}

const isOpen = ref(false)
const launcher = ref<HTMLButtonElement | null>(null)
const panel = ref<HTMLDialogElement | null>(null)
const fullScreen = window.matchMedia('(max-width: 760px)')
let invoker: HTMLElement | null = null
const draft = ref('')
const topicContext = ref<TopicContext | null>(null)
const turns = ref<ConversationTurn[]>([])
const stage = ref<AgentStage>('idle')
const processSteps = ref<ProcessStep[]>([])
const sources = ref<string[]>([])
const selectedSources = ref<string[]>([])
const sourceLabels = ref<Record<string, string>>({})
const sourcePickerOpen = ref(false)
const sourceSearch = ref('')
const sourceError = ref('')
const loadingSources = ref(false)
const streamEnded = ref(false)
const inputElement = ref<HTMLTextAreaElement | null>(null)
const conversationElement = ref<HTMLElement | null>(null)
const sourcePickerElement = ref<HTMLElement | null>(null)
const sourceButtonElement = ref<HTMLButtonElement | null>(null)
const sourceSearchElement = ref<HTMLInputElement | null>(null)
const controller = ref<AbortController | null>(null)
let runStartedAt = 0
let firstDeltaSent = false

const SESSION_KEY = 'hotday-agent-session-id'

const createSessionId = () => {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID()
  return `agent-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

const getSessionId = () => {
  let id = sessionStorage.getItem(SESSION_KEY)
  if (!id) {
    id = createSessionId()
    sessionStorage.setItem(SESSION_KEY, id)
  }
  return id
}

const activeTurn = computed<ConversationTurn | null>(() =>
  turns.value.length ? turns.value[turns.value.length - 1] : null,
)
const safeTopicUrl = computed(() => safeExternalUrl(topicContext.value?.url))
const isRunning = computed(() =>
  ['connecting', 'planning', 'searching', 'fetching', 'comparing', 'generating'].includes(
    stage.value,
  ),
)
const canSend = computed(
  () => draft.value.trim().length > 0 && selectedSources.value.length > 0 && !isRunning.value,
)
const sourceSummary = computed(() => {
  if (!sources.value.length) {
    return loadingSources.value ? ui('加载来源', 'Loading sources') : ui('暂无来源', 'No sources')
  }
  if (selectedSources.value.length === sources.value.length) {
    return ui(`全部来源 ${sources.value.length}`, `All sources (${sources.value.length})`)
  }
  const count = `${selectedSources.value.length}/${sources.value.length}`
  return ui(`已选 ${count}`, `${count} selected`)
})
const filteredSources = computed(() => {
  const query = sourceSearch.value.trim().toLocaleLowerCase()
  if (!query) return sources.value

  return sources.value.filter((source) => {
    const label = sourceLabels.value[source] || source
    return source.toLocaleLowerCase().includes(query) || label.toLocaleLowerCase().includes(query)
  })
})

const stageLabels = computed<Record<AgentStage, string>>(() => ({
  idle: ui('等待提问', 'Ready for a question'),
  connecting: ui('正在连接热点助手', 'Connecting to HotDay'),
  planning: ui('正在理解问题', 'Reading your question'),
  searching: ui('正在检索相关热点', 'Searching for related topics'),
  fetching: ui('正在读取新闻来源', 'Reading news sources'),
  comparing: ui('正在比较不同报道', 'Comparing reports'),
  generating: ui('正在生成回答', 'Writing a response'),
  completed: ui('回答已完成', 'Response complete'),
  stopped: ui('已停止生成', 'Stopped'),
  error: ui('生成失败', 'Response failed'),
}))

const visibleSteps = computed(() => {
  return processSteps.value.map((step, index) => ({
    ...step,
    state:
      index === processSteps.value.length - 1 && step.stage === stage.value && isRunning.value
        ? 'active'
        : 'complete',
  }))
})

const scrollToLatest = async (force = false) => {
  // Check the previous DOM before Vue inserts streamed text. Let a reader who
  // scrolled up stay there until they return to the bottom or ask a question.
  const el = conversationElement.value
  if (props.editorial && !force && el && el.scrollHeight - el.clientHeight - el.scrollTop > 24)
    return
  await nextTick()
  if (conversationElement.value) {
    conversationElement.value.scrollTop = conversationElement.value.scrollHeight
  }
}

const focusInput = async () => {
  await nextTick()
  inputElement.value?.focus({ preventScroll: props.editorial })
}

// The full-screen assistant blocks the page. On desktop the feed remains usable.
function showPanel() {
  const el = panel.value
  if (!isOpen.value || !el) return
  if (el.open && el.matches(':modal') !== fullScreen.matches) el.close()
  if (!el.open) {
    if (fullScreen.matches) el.showModal()
    else el.show()
  }
  if (props.editorial && fullScreen.matches) el.focus({ preventScroll: true })
  else inputElement.value?.focus({ preventScroll: props.editorial })
}

const open = (entrySource: 'global' | 'rank_card' = 'global') => {
  invoker = document.activeElement instanceof HTMLElement ? document.activeElement : null
  isOpen.value = true
  void loadSources()
  void nextTick(showPanel)
  trackAgentEvent('agent_panel_open', { entry_source: entrySource })
}

function restoreFocus() {
  if (isOpen.value) return
  const target = invoker?.isConnected && invoker !== document.body ? invoker : launcher.value
  target?.focus({ preventScroll: true })
  invoker = null
}

function afterLeave(el: Element) {
  if (!props.editorial) return
  if (el instanceof HTMLDialogElement && el.open) el.close()
  restoreFocus()
}

function onCancel(event: Event) {
  if (!props.editorial) return
  event.preventDefault()
  if (sourcePickerOpen.value) finishSelection()
  else close()
}

const close = () => {
  if (!isOpen.value) return
  // Native close hides the dialog immediately. Keep the reader panel open
  // through Vue's leave transition so the modal scroll lock lasts to its end.
  if (!props.editorial) panel.value?.close()
  isOpen.value = false
  if (!props.editorial) void nextTick(restoreFocus)
  sourcePickerOpen.value = false
  trackAgentEvent('agent_panel_close', {
    run_active: isRunning.value,
    conversation_turns: turns.value.length,
  })
}

const openForTopic = (topic: TopicContext) => {
  topicContext.value = topic
  draft.value = ui('帮我看看这件事的最新进展', 'What’s the latest on this story?')
  open('rank_card')
  trackAgentEvent('agent_topic_context_add', {
    platform: topic.source,
    context_count: 1,
  })
}

const newConversation = () => {
  if (props.editorial) closeSourcePicker()
  const previousTurns = turns.value.length
  if (isRunning.value) stopGeneration()
  turns.value = []
  topicContext.value = null
  draft.value = ''
  stage.value = 'idle'
  processSteps.value = []
  sessionStorage.setItem(SESSION_KEY, createSessionId())
  void focusInput()
  if (previousTurns > 0) {
    trackAgentEvent('agent_session_clear', { conversation_turns: previousTurns })
  }
}

const loadSources = async () => {
  if (sources.value.length || loadingSources.value) return
  loadingSources.value = true
  sourceError.value = ''
  try {
    const config = await getAgentSourceConfig()
    sources.value = Array.isArray(config.sources) ? config.sources : []
    sourceLabels.value = config.labels || {}
    const defaults = Array.isArray(config.default_selected)
      ? config.default_selected
      : sources.value
    selectedSources.value = defaults.filter((source) => sources.value.includes(source))
  } catch (error) {
    sourceError.value =
      error instanceof Error ? error.message : ui('无法加载来源', 'Couldn’t load sources.')
  } finally {
    loadingSources.value = false
  }
}

const toggleSource = (source: string) => {
  selectedSources.value = selectedSources.value.includes(source)
    ? selectedSources.value.filter((item) => item !== source)
    : [...selectedSources.value, source]
}

const selectAllSources = () => {
  selectedSources.value = [...sources.value]
}

const toggleSourcePicker = async () => {
  sourcePickerOpen.value = !sourcePickerOpen.value
  if (sourcePickerOpen.value) {
    await nextTick()
    sourceSearchElement.value?.focus({ preventScroll: props.editorial })
  }
}

const closeSourcePicker = () => {
  sourcePickerOpen.value = false
}

const handleDocumentPointerDown = (event: PointerEvent) => {
  if (!sourcePickerOpen.value) return
  const target = event.target as Node
  if (sourcePickerElement.value?.contains(target) || sourceButtonElement.value?.contains(target)) {
    return
  }
  closeSourcePicker()
}

const handleDocumentKeydown = (event: KeyboardEvent) => {
  if (event.key !== 'Escape' || event.isComposing || event.defaultPrevented) return
  if (!sourcePickerOpen.value) {
    if (
      !fullScreen.matches &&
      event.target instanceof Node &&
      panel.value?.contains(event.target)
    ) {
      close()
    }
    return
  }
  event.preventDefault()
  closeSourcePicker()
  sourceButtonElement.value?.focus({ preventScroll: props.editorial })
}

const setStage = (nextStage: AgentStage) => {
  stage.value = nextStage
}

const recordProcessStep = (nextStage: string, message?: unknown) => {
  if (nextStage === 'generating') return

  const label =
    typeof message === 'string' && message.trim()
      ? message.trim()
      : stageLabels.value[nextStage as AgentStage] || nextStage
  const previous = processSteps.value[processSteps.value.length - 1]
  if (previous?.stage === nextStage && previous.label === label) return
  processSteps.value.push({ stage: nextStage, label })
}

const upsertReasoning = (data: Record<string, unknown>) => {
  const turn = activeTurn.value
  if (!turn) return

  const id = String(data.id || `reasoning-${data.round || 1}`)
  let item = turn.executionItems.find(
    (candidate) => candidate.kind === 'reasoning' && candidate.id === id,
  )
  if (!item) {
    item = {
      kind: 'reasoning',
      id,
      label: data.round
        ? ui(`第 ${data.round} 轮分析`, `Analysis round ${data.round}`)
        : ui('执行思路', 'Analysis'),
      text: '',
      status: 'running',
    }
    turn.executionItems.push(item)
  }

  if (typeof data.delta === 'string') item.text = `${item.text || ''}${data.delta}`
  if (typeof data.text === 'string' && data.text) item.text = data.text
  item.status = data.status === 'completed' ? 'completed' : 'running'
}

const addToolCall = (data: Record<string, unknown>) => {
  const turn = activeTurn.value
  if (!turn) return

  const id = String(data.call_id || `tool-${turn.executionItems.length}`)
  const existing = turn.executionItems.find(
    (candidate) => candidate.kind === 'tool' && candidate.id === id,
  )
  if (existing) return

  turn.executionItems.push({
    kind: 'tool',
    id,
    label: String(data.label || ui('调用热点工具', 'Using the trends tool')),
    detail: typeof data.detail === 'string' ? data.detail : '',
    status: 'running',
  })
}

const completeToolCall = (data: Record<string, unknown>) => {
  const turn = activeTurn.value
  if (!turn) return

  const id = String(data.call_id || '')
  let item = turn.executionItems.find(
    (candidate) => candidate.kind === 'tool' && candidate.id === id,
  )
  if (!item) {
    item = {
      kind: 'tool',
      id: id || `tool-result-${turn.executionItems.length}`,
      label: ui('热点工具', 'Trends tool'),
      status: 'running',
    }
    turn.executionItems.push(item)
  }

  const nextStatus = String(data.status || 'completed')
  item.status = ['completed', 'failed', 'skipped'].includes(nextStatus)
    ? (nextStatus as ExecutionItem['status'])
    : 'completed'
  item.summary = typeof data.summary === 'string' ? data.summary : ''
  item.durationMs = Number.isFinite(Number(data.duration_ms)) ? Number(data.duration_ms) : undefined
}

const executionSummary = (turn: ConversationTurn) => {
  for (let i = turn.executionItems.length - 1; i >= 0; i--) {
    const item = turn.executionItems[i]
    if (item.status === 'running') return item.label
  }
  const count = turn.executionItems.length
  return ui(`${count} 项执行记录`, `${count} ${count === 1 ? 'step' : 'steps'}`)
}

const handleStreamEvent = (event: AgentStreamEvent) => {
  if (event.event === 'meta') {
    setStage('planning')
    recordProcessStep('planning')
    if (runStartedAt) {
      trackAgentEvent('agent_run_connected', {
        connect_ms: Math.round(performance.now() - runStartedAt),
      })
    }
  } else if (event.event === 'status') {
    const nextStage = String(event.data.stage || '') as AgentStage
    if (nextStage in stageLabels.value) {
      setStage(nextStage)
      recordProcessStep(nextStage, event.data.message)
    }
  } else if (event.event === 'reasoning') {
    upsertReasoning(event.data)
    void scrollToLatest()
  } else if (event.event === 'tool_call') {
    addToolCall(event.data)
    void scrollToLatest()
  } else if (event.event === 'tool_result') {
    completeToolCall(event.data)
    void scrollToLatest()
  } else if (event.event === 'delta') {
    setStage('generating')
    if (activeTurn.value) activeTurn.value.answer += String(event.data.text || '')
    if (!firstDeltaSent) {
      firstDeltaSent = true
      const turn = activeTurn.value
      const toolStageSeen = turn ? turn.executionItems.some((item) => item.kind === 'tool') : false
      trackAgentEvent('agent_first_delta', {
        first_delta_ms: runStartedAt ? Math.round(performance.now() - runStartedAt) : 0,
        tool_stage_seen: toolStageSeen,
      })
    }
    void scrollToLatest()
  } else if (event.event === 'citation') {
    const citation = parseCitation(event.data.citation ?? event.data)
    const citations = activeTurn.value?.citations
    if (!citation || !citations) return
    if (
      citations.some(
        (item) => item.source_id === citation.source_id || item.number === citation.number,
      )
    ) {
      return
    }
    citations.push(citation)
    citations.sort((a, b) => a.number - b.number)
  } else if (event.event === 'warning') {
    if (activeTurn.value) {
      activeTurn.value.warning = agentErrorMessage(event.data, '', language.value)
    }
  } else if (event.event === 'done') {
    streamEnded.value = true
    setStage('completed')
    const turn = activeTurn.value
    trackAgentEvent('agent_run_complete', {
      duration_ms: runStartedAt ? Math.round(performance.now() - runStartedAt) : 0,
      citation_count: turn ? turn.citations.length : 0,
      finish_reason: 'complete',
      output_length_bucket: lengthBucket(turn ? turn.answer.length : 0),
    })
  } else if (event.event === 'error') {
    streamEnded.value = true
    const message = agentErrorMessage(
      event.data,
      ui('热点助手暂时无法回答，请重试', 'The assistant is unavailable. Please try again.'),
      language.value,
    )
    const errorCode = String(event.data.code || 'UNKNOWN')
    if (activeTurn.value) {
      activeTurn.value.error = message
      activeTurn.value.errorCode = errorCode
      activeTurn.value.incomplete = Boolean(activeTurn.value.answer)
    }
    trackAgentEvent('agent_run_error', {
      error_code: errorCode,
      retryable: Boolean(event.data.retryable),
      partial_content: Boolean(activeTurn.value?.answer),
    })
    setStage(errorCode === 'RUN_CANCELLED' ? 'stopped' : 'error')
  }
}

const buildQuestion = (question: string) => {
  if (!topicContext.value) return question
  return `${question}\n\n当前热点：${topicContext.value.title}`
}

const send = async () => {
  if (!canSend.value) return

  const question = draft.value.trim()
  const sessionId = getSessionId()
  runStartedAt = performance.now()
  firstDeltaSent = false
  trackAgentEvent('agent_message_submit', {
    input_length_bucket: lengthBucket(question.length),
    context_count: topicContext.value ? 1 : 0,
    turn_index: turns.value.length + 1,
  })
  const turn: ConversationTurn = {
    id: `${Date.now()}`,
    question,
    answer: '',
    askedAt: new Date(),
    citations: [],
    executionItems: [],
    executionExpanded: false,
  }

  turns.value.push(turn)
  draft.value = ''
  processSteps.value = []
  setStage('connecting')
  streamEnded.value = false
  controller.value = new AbortController()
  sourcePickerOpen.value = false
  await scrollToLatest(true)

  try {
    await streamAgentMessage(
      sessionId,
      {
        role: 'user',
        content: buildQuestion(question),
        platform: selectedSources.value,
        timestamp: Math.floor(Date.now() / 1000),
        session_id: sessionId,
      },
      controller.value.signal,
      handleStreamEvent,
      language.value,
    )

    if (!streamEnded.value) {
      turn.error = props.editorial
        ? ui(
            '网络连接中断，已收到的内容会保留。',
            'Connection lost. The partial response is still here.',
          )
        : ui('连接提前结束，请重新尝试', 'The connection ended early. Please try again.')
      turn.incomplete = Boolean(turn.answer)
      setStage('error')
    }
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      turn.incomplete = Boolean(turn.answer)
      setStage('stopped')
    } else {
      turn.error =
        error instanceof Error
          ? error.message
          : ui('请求失败，请重试', 'Request failed. Please try again.')
      turn.incomplete = Boolean(turn.answer)
      setStage('error')
    }
  } finally {
    controller.value = null
    await scrollToLatest()
  }
}

const stopGeneration = () => {
  const sessionId = getSessionId()
  trackAgentEvent('agent_run_cancel', {
    elapsed_ms: runStartedAt ? Math.round(performance.now() - runStartedAt) : 0,
    stage: stage.value,
  })
  controller.value?.abort()
  controller.value = null
  if (activeTurn.value) activeTurn.value.incomplete = Boolean(activeTurn.value.answer)
  setStage('stopped')
  void cancelAgentRun(sessionId).catch(() => undefined)
}

const retry = () => {
  const previousQuestion = activeTurn.value?.question
  if (!previousQuestion) return
  trackAgentEvent('agent_run_retry', {
    previous_error_code: activeTurn.value?.errorCode || 'unknown',
  })
  draft.value = previousQuestion
  void send()
}

const pickSuggestion = (suggestionId: string, text: string) => {
  draft.value = text
  void focusInput()
  trackAgentEvent('agent_suggestion_click', { suggestion_id: suggestionId })
}

const trackCitationClick = (citation: Citation) => {
  trackAgentEvent('agent_citation_click', {
    citation_position: citation.number,
    platform: citation.platform || 'unknown',
  })
}

const submitFeedback = (turn: ConversationTurn, rating: 'up' | 'down') => {
  if (turn.rating === rating) return
  turn.rating = rating
  trackAgentEvent('agent_feedback_submit', { rating })
}

const removeTopicContext = () => {
  if (!topicContext.value) return
  const platform = topicContext.value.source
  topicContext.value = null
  trackAgentEvent('agent_topic_context_remove', {
    platform,
    context_count: 0,
  })
}

const openLauncher = () => {
  trackAgentEvent('agent_launcher_click', { panel_was_open: false })
  open('global')
}

const isTurnFinalized = (turn: ConversationTurn) =>
  turn !== activeTurn.value || ['completed', 'stopped', 'error'].includes(stage.value)

const handleComposerKeydown = (event: KeyboardEvent) => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault()
    void send()
  }
}

const formatTime = (date: Date) =>
  new Intl.DateTimeFormat(language.value, {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date)

const citationLabel = (citation: Citation) =>
  sourceLabels.value[citation.platform] || citation.platform || ui('热点来源', 'Source')

onMounted(() => {
  fullScreen.addEventListener('change', showPanel)
  document.addEventListener('pointerdown', handleDocumentPointerDown)
  document.addEventListener('keydown', handleDocumentKeydown)

  trackAgentEvent('agent_entry_impression', { entry_source: 'global' })

  const existingSession = sessionStorage.getItem(SESSION_KEY)
  if (existingSession) {
    trackAgentEvent('agent_session_restore', { result: 'restored' })
  } else {
    getSessionId()
    trackAgentEvent('agent_session_create', { result: 'created' })
  }
})
onBeforeUnmount(() => {
  fullScreen.removeEventListener('change', showPanel)
  controller.value?.abort()
  document.removeEventListener('pointerdown', handleDocumentPointerDown)
  document.removeEventListener('keydown', handleDocumentKeydown)
})

defineExpose({ open, openForTopic })
</script>

<template>
  <button
    v-if="!isOpen"
    ref="launcher"
    type="button"
    class="agent-launcher"
    :aria-label="t('app.openAssistant')"
    :title="t('app.openAssistant')"
    aria-haspopup="dialog"
    @click="openLauncher"
  >
    <RocketLaunchIcon aria-hidden="true" />
    <span>{{ t('app.openAssistant') }}</span>
  </button>

  <Transition name="agent-panel" @after-leave="afterLeave">
    <dialog
      v-if="isOpen"
      ref="panel"
      class="agent-panel"
      :class="{ 'ed-assistant': editorial }"
      :lang="language"
      :aria-label="ui('热点助手', 'HotDay AI')"
      @cancel="onCancel"
      @close="!panel?.open && close()"
    >
      <template v-if="editorial">
        <header class="ed-heading">
          <button class="ed-back" type="button" :aria-label="ui('返回', 'Back')" @click="close">
            <img src="./agent-art/back.svg" alt="" /><img
              class="ed-night"
              src="./agent-art/back-night.svg"
              alt=""
            />
          </button>
          <h2>{{ ui('热点助手', 'HotDay AI') }}</h2>
          <button type="button" class="ed-new" @click="newConversation">
            <img src="./agent-art/plus.svg" alt="" /><img
              class="ed-night"
              src="./agent-art/plus-night.svg"
              alt=""
            />{{ ui('新对话', 'New chat') }}
          </button>
          <button
            class="ed-close"
            type="button"
            :aria-label="ui('关闭热点助手', 'Close HotDay AI')"
            @click="close"
          >
            <img src="./agent-art/close.svg" alt="" /><img
              class="ed-night"
              src="./agent-art/close-night.svg"
              alt=""
            />
          </button>
        </header>

        <section ref="conversationElement" class="ed-scroll">
          <div v-if="!turns.length && !topicContext" class="ed-intro">
            <h3>{{ ui('从热点开始提问', 'Ask about a trending topic') }}</h3>
            <p>
              {{
                ui(
                  '我会从已收录的热点和新闻来源中检索、阅读并整理回答。',
                  'I’ll search HotDay’s rankings and news sources and summarize what I find.',
                )
              }}
            </p>
            <div>
              <button type="button" @click="askSuggestion" :disabled="loadingSources">
                {{ snowQuestion }}<img src="./agent-art/prompt.svg" alt="" />
              </button>
              <button type="button" @click="suggestStory">
                {{ topicExample }}<img src="./agent-art/prompt.svg" alt="" />
              </button>
            </div>
          </div>
          <section
            v-if="topicContext && (!turns.length || !isRunning)"
            class="ed-topic"
            :aria-label="ui('当前热点', 'Current topic')"
          >
            <h3>{{ ui('话题已添加', 'Topic added') }}</h3>
            <div>
              <div class="ed-topic-line">
                <span>{{
                  ui(
                    '来自' + topicContext.source + '  ·  第 ' + topicContext.rank + ' 名',
                    'From ' + topicContext.source + '  ·  #' + topicContext.rank,
                  )
                }}</span>
                <button
                  type="button"
                  :aria-label="ui('移除热点上下文', 'Remove topic')"
                  @click="removeTopicContext"
                >
                  <img src="./agent-art/clear.svg" alt="" />
                </button>
              </div>
              <a
                v-if="safeTopicUrl"
                :href="safeTopicUrl"
                target="_blank"
                rel="noopener noreferrer nofollow"
                >{{ topicContext.title }}</a
              >
              <strong v-else>{{ topicContext.title }}</strong>
            </div>
            <p v-if="!turns.length">
              {{
                ui(
                  '可以直接发送，也可以修改下方的问题。',
                  'Send the question below or edit it first.',
                )
              }}
            </p>
          </section>

          <article class="ed-turn" v-for="turn in turns" :key="turn.id">
            <p class="ed-question">{{ turn.question }}</p>
            <template v-if="turn === activeTurn && isRunning">
              <section v-if="!turn.answer" class="ed-progress">
                <h3>{{ stageLabels[stage] }}</h3>
                <ol>
                  <li
                    v-for="(item, i) in milestones"
                    :key="item.stage"
                    :aria-current="currentStep === i ? 'step' : undefined"
                  >
                    <img
                      v-if="i < currentStep"
                      src="./agent-art/done.svg"
                      :alt="ui('完成', 'Done')"
                    />
                    <span v-else>{{ String(i + 1).padStart(2, '0') }}</span
                    >{{ item.label }}
                  </li>
                </ol>
              </section>
              <hr />
              <button class="ed-outline ed-stop" type="button" @click="stopGeneration">
                {{ ui('停止生成', 'Stop generating') }}
              </button>
            </template>
            <div
              v-if="turn.answer || (turn.executionItems.length && !isRunning)"
              class="ed-process"
            >
              <button
                class="ed-toggle"
                type="button"
                :aria-expanded="turn.executionExpanded"
                @click="turn.executionExpanded = !turn.executionExpanded"
              >
                <span class="ed-icon"
                  ><img src="./agent-art/read.svg" alt="" /><img
                    class="ed-night"
                    src="./agent-art/read-night.svg"
                    alt=""
                /></span>
                {{ readSummary(turn) }}<span>·</span>{{ ui('执行详情', 'Activity') }}
                <span class="ed-icon"
                  ><img src="./agent-art/down.svg" alt="" /><img
                    class="ed-night"
                    src="./agent-art/down-night.svg"
                    alt=""
                /></span>
              </button>
              <div v-if="turn.executionExpanded" class="ed-log">
                <article v-for="item in turn.executionItems" :key="item.kind + item.id">
                  <strong>{{ item.label }}</strong>
                  <p v-if="item.kind === 'reasoning' && item.text">{{ item.text }}</p>
                  <p v-else-if="item.detail">{{ item.detail }}</p>
                  <small v-if="item.summary"
                    >{{ item.summary }}
                    <template v-if="item.durationMs !== undefined"
                      >· {{ item.durationMs }}ms</template
                    ></small
                  >
                </article>
                <p v-if="!turn.executionItems.length">
                  {{ ui('本次回答没有额外的执行记录。', 'No further activity was reported.') }}
                </p>
              </div>
            </div>
            <div
              v-if="turn.answer"
              class="ed-answer"
              v-html="renderCitedAnswer(turn.answer, turn.citations)"
            ></div>
            <p v-if="turn.warning" role="status">{{ turn.warning }}</p>
            <section v-if="turn.citations.length" class="ed-citations">
              <h4>{{ ui('参考热点', 'Sources') }}  {{ turn.citations.length }}</h4>
              <a
                v-for="citation in turn.citations"
                :key="citation.source_id"
                target="_blank"
                rel="noopener noreferrer nofollow"
                :href="citation.url"
                @click="trackCitationClick(citation)"
              >
                <span
                  ><b>[{{ citation.number }}]</b> {{ citation.title || citation.url }}</span
                >
                <small
                  >{{ citationLabel(citation) }}<img src="./agent-art/link.svg" alt="" /><img
                    class="ed-night"
                    src="./agent-art/link-night.svg"
                    alt=""
                /></small>
              </a>
            </section>
            <div
              v-if="turn.answer && isTurnFinalized(turn)"
              class="ed-feedback"
              role="group"
              :aria-label="ui('回答反馈', 'Rate this response')"
            >
              <button
                type="button"
                :aria-pressed="turn.rating === 'up'"
                :aria-label="ui('回答有帮助', 'Helpful')"
                @click="submitFeedback(turn, 'up')"
              >
                <img src="./agent-art/upvote.svg" alt="" /><img
                  class="ed-night"
                  src="./agent-art/upvote-night.svg"
                  alt=""
                />
              </button>
              <button
                type="button"
                :aria-pressed="turn.rating === 'down'"
                :aria-label="ui('回答没有帮助', 'Not helpful')"
                @click="submitFeedback(turn, 'down')"
              >
                <img src="./agent-art/downvote.svg" alt="" /><img
                  class="ed-night"
                  src="./agent-art/downvote-night.svg"
                  alt=""
                />
              </button>
            </div>
            <template v-if="turn.error">
              <h3 class="ed-error">
                <img src="./agent-art/error.svg" alt="" />{{
                  ui('没有完成这次回答', 'The response is incomplete')
                }}
              </h3>
              <p role="alert">{{ turn.error }}</p>
              <button
                v-if="turn === activeTurn && stage === 'error'"
                class="ed-outline"
                type="button"
                @click="retry"
              >
                {{ ui('重新尝试', 'Try again') }}
              </button>
            </template>
            <p v-else-if="turn === activeTurn && stage === 'stopped'">
              {{
                ui(
                  '已停止生成，已收到的内容会保留。',
                  'Stopped. The partial response is still here.',
                )
              }}
            </p>
          </article>
        </section>

        <footer class="ed-foot">
          <section
            v-if="sourcePickerOpen"
            class="ed-sources"
            ref="sourcePickerElement"
            role="dialog"
            :aria-label="ui('选择查询来源', 'Choose sources')"
          >
            <header>
              <h3>{{ ui('查询来源', 'Sources') }}</h3>
              <button type="button" @click="finishSelection">{{ ui('完成', 'Done') }}</button>
            </header>
            <label class="ed-search">
              <img src="./agent-art/search.svg" alt="" />
              <input
                ref="sourceSearchElement"
                type="search"
                v-model="sourceSearch"
                :placeholder="ui('搜索来源', 'Search sources')"
                :aria-label="ui('搜索查询来源', 'Search available sources')"
              />
            </label>
            <p v-if="sourceError" role="alert">
              {{ sourceError }}
              <button type="button" @click="loadSources">{{ ui('重试', 'Retry') }}</button>
            </p>
            <div v-else class="ed-source-list">
              <label
                >{{ ui('全部选择', 'Select all')
                }}<input type="checkbox" :checked="allSelected" @change="showAllSources"
              /></label>
              <label v-for="source in filteredSources" :key="source"
                >{{ sourceLabels[source] || source
                }}<input
                  type="checkbox"
                  :checked="selectedSources.includes(source)"
                  @change="toggleSource(source)"
              /></label>
              <p v-if="!filteredSources.length">
                {{ ui('没有匹配的来源', 'No matching sources') }}
              </p>
            </div>
          </section>
          <span class="sr-only" role="status">{{
            stage === 'idle' ? '' : stageLabels[stage]
          }}</span>
          <div class="ed-composer">
            <textarea
              ref="inputElement"
              v-model="draft"
              rows="1"
              :placeholder="
                turns.length
                  ? ui('继续追问…', 'Ask a follow-up…')
                  : ui('输入你的问题…', 'Ask a question…')
              "
              :disabled="isRunning"
              :aria-label="ui('向热点助手提问', 'Ask HotDay AI')"
              @keydown="handleComposerKeydown"
            ></textarea>
            <div>
              <button
                type="button"
                class="ed-picker"
                ref="sourceButtonElement"
                :aria-expanded="sourcePickerOpen"
                @click="toggleSourcePicker"
              >
                <span class="ed-icon"
                  ><img src="./agent-art/source.svg" alt="" /><img
                    class="ed-night"
                    src="./agent-art/source-night.svg"
                    alt=""
                /></span>
                <span>{{ readerSources }}</span>
                <span class="ed-icon"
                  ><img src="./agent-art/down.svg" alt="" /><img
                    class="ed-night"
                    src="./agent-art/down-night.svg"
                    alt=""
                /></span>
              </button>
              <button
                type="button"
                class="ed-send"
                :disabled="!canSend"
                :aria-label="ui('发送', 'Send')"
                @click="send"
              >
                <img src="./agent-art/send.svg" alt="" /><img
                  class="ed-night"
                  src="./agent-art/send-night.svg"
                  alt=""
                />
              </button>
            </div>
          </div>
          <p>
            {{
              ui('回答由 AI 生成，请核对原文。', 'AI-generated answer. Check the original sources.')
            }}
          </p>
        </footer>
      </template>
      <template v-else>
        <header class="agent-header">
          <button
            type="button"
            class="agent-mobile-back"
            :aria-label="ui('返回', 'Back')"
            @click="close"
          >
            <ArrowLeftIcon />
          </button>
          <h2>{{ ui('热点助手', 'HotDay AI') }}</h2>
          <button type="button" class="agent-new-conversation" @click="newConversation">
            <PlusIcon />
            <span>{{ ui('新对话', 'New chat') }}</span>
          </button>
          <button
            type="button"
            class="agent-close"
            :aria-label="ui('关闭热点助手', 'Close HotDay AI')"
            @click="close"
          >
            <XMarkIcon />
          </button>
        </header>

        <section
          v-if="topicContext"
          class="agent-context"
          :aria-label="ui('当前热点', 'Current topic')"
        >
          <div class="agent-context-body">
            <span
              >{{ ui('来自：', 'From ') }}{{ topicContext.source }} #{{ topicContext.rank }}</span
            >
            <a
              v-if="safeTopicUrl"
              :href="safeTopicUrl"
              target="_blank"
              rel="noopener noreferrer nofollow"
            >
              {{ topicContext.title }}
            </a>
            <strong v-else>{{ topicContext.title }}</strong>
          </div>
          <button
            type="button"
            class="agent-context-remove"
            :aria-label="ui('移除热点上下文', 'Remove topic')"
            @click="removeTopicContext"
          >
            <XMarkIcon />
          </button>
        </section>

        <section ref="conversationElement" class="agent-conversation">
          <div v-if="!turns.length" class="agent-empty">
            <MagnifyingGlassIcon />
            <h3>{{ ui('从热点开始提问', 'Ask about a trending topic') }}</h3>
            <p>
              {{
                ui(
                  '我会从已收录的热点和新闻来源中检索、阅读并整理回答。',
                  'I’ll search HotDay’s rankings and news sources and summarize what I find.',
                )
              }}
            </p>
            <button type="button" @click="pickSuggestion('today_hot', dailyQuestion)">
              {{ dailyQuestion }}
            </button>
            <button type="button" @click="pickSuggestion('compare_platforms', compareQuestion)">
              {{ ui('对比不同平台的热门话题', 'Compare trends across platforms') }}
            </button>
          </div>

          <article v-for="turn in turns" :key="turn.id" class="agent-turn">
            <div class="agent-user-row">
              <p>{{ turn.question }}</p>
              <time>{{ formatTime(turn.askedAt) }}</time>
            </div>

            <ol v-if="turn === activeTurn && visibleSteps.length" class="agent-steps">
              <li
                v-for="(step, stepIndex) in visibleSteps"
                :key="`${step.stage}-${stepIndex}`"
                :data-state="step.state"
              >
                <span class="agent-step-marker">
                  <CheckIcon v-if="step.state === 'complete'" />
                  <span v-else-if="step.state === 'active'" class="agent-spinner"></span>
                </span>
                <span>{{ step.label }}</span>
              </li>
            </ol>

            <section v-if="turn.executionItems.length" class="agent-execution">
              <button
                type="button"
                class="agent-execution-toggle"
                :aria-expanded="turn.executionExpanded"
                @click="turn.executionExpanded = !turn.executionExpanded"
              >
                <span class="agent-execution-symbol">&gt;_</span>
                <span class="agent-execution-title">
                  <strong>{{ ui('执行详情', 'Activity') }}</strong>
                  <small>{{ executionSummary(turn) }}</small>
                </span>
                <ChevronDownIcon :data-open="turn.executionExpanded" />
              </button>

              <div v-if="turn.executionExpanded" class="agent-execution-list">
                <article
                  v-for="item in turn.executionItems"
                  :key="`${item.kind}-${item.id}`"
                  class="agent-execution-item"
                  :data-status="item.status"
                >
                  <span class="agent-execution-marker">
                    <span v-if="item.status === 'running'" class="agent-spinner"></span>
                    <CheckIcon v-else-if="item.status === 'completed'" />
                    <span v-else>—</span>
                  </span>
                  <div>
                    <strong>{{ item.label }}</strong>
                    <p v-if="item.kind === 'reasoning' && item.text">{{ item.text }}</p>
                    <p v-else-if="item.detail">{{ item.detail }}</p>
                    <small v-if="item.summary">
                      {{ item.summary }}
                      <template v-if="item.durationMs !== undefined">
                        · {{ item.durationMs }}ms
                      </template>
                    </small>
                  </div>
                </article>
              </div>
            </section>

            <div v-if="turn.answer" class="agent-answer">
              <div
                class="agent-answer-markdown"
                v-html="renderCitedAnswer(turn.answer, turn.citations)"
              ></div>
              <span
                v-if="turn === activeTurn && stage === 'generating'"
                class="agent-cursor"
              ></span>
            </div>

            <div
              v-if="turn.answer && isTurnFinalized(turn)"
              class="agent-feedback"
              role="group"
              :aria-label="ui('回答反馈', 'Rate this response')"
            >
              <button
                type="button"
                :aria-pressed="turn.rating === 'up'"
                :aria-label="ui('回答有帮助', 'Helpful')"
                @click="submitFeedback(turn, 'up')"
              >
                <HandThumbUpIcon />
              </button>
              <button
                type="button"
                :aria-pressed="turn.rating === 'down'"
                :aria-label="ui('回答没有帮助', 'Not helpful')"
                @click="submitFeedback(turn, 'down')"
              >
                <HandThumbDownIcon />
              </button>
            </div>

            <p v-if="turn.warning" class="agent-warning" role="status">
              {{ turn.warning }}
            </p>

            <div
              v-if="turn === activeTurn && (stage === 'connecting' || stage === 'generating')"
              class="agent-live-status"
            >
              <span class="agent-spinner"></span>
              <span>{{ stageLabels[stage] }}</span>
            </div>

            <section v-if="turn.citations.length" class="agent-citations">
              <div class="agent-citation-heading">
                <strong>{{ ui('参考热点', 'Sources') }} {{ turn.citations.length }}</strong>
                <span></span>
              </div>
              <a
                v-for="citation in turn.citations"
                :key="citation.source_id"
                :href="citation.url"
                target="_blank"
                rel="noopener noreferrer nofollow"
                class="agent-citation"
                @click="trackCitationClick(citation)"
              >
                <strong>{{ citationLabel(citation) }}</strong>
                <span>[{{ citation.number }}] {{ citation.title || citation.url }}</span>
              </a>
            </section>

            <div v-if="turn.error" class="agent-error" role="alert">
              <strong>{{ ui('没有完成这次回答', 'The response is incomplete') }}</strong>
              <span>{{ turn.error }}</span>
              <button v-if="stage === 'error'" type="button" @click="retry">
                <ArrowPathIcon />
                {{ ui('重新尝试', 'Try again') }}
              </button>
            </div>

            <p v-else-if="turn.incomplete && stage === 'stopped'" class="agent-stopped">
              {{
                ui(
                  '已停止生成，已收到的内容会保留。',
                  'Stopped. The partial response is still here.',
                )
              }}
            </p>
          </article>
        </section>

        <footer class="agent-composer-wrap">
          <div
            v-if="sourcePickerOpen"
            ref="sourcePickerElement"
            class="agent-source-picker"
            role="dialog"
            :aria-label="ui('选择查询来源', 'Choose sources')"
          >
            <header>
              <strong>{{ ui('查询来源', 'Sources') }}</strong>
              <button type="button" @click="selectAllSources">
                {{ ui('全部选择', 'Select all') }}
              </button>
            </header>
            <div class="agent-source-search">
              <MagnifyingGlassIcon aria-hidden="true" />
              <input
                ref="sourceSearchElement"
                v-model="sourceSearch"
                type="search"
                :placeholder="ui('搜索来源', 'Search sources')"
                :aria-label="ui('搜索查询来源', 'Search available sources')"
              />
            </div>
            <p v-if="sourceError" class="agent-source-error">{{ sourceError }}</p>
            <div v-else class="agent-source-list">
              <label v-for="source in filteredSources" :key="source">
                <input
                  type="checkbox"
                  :checked="selectedSources.includes(source)"
                  @change="toggleSource(source)"
                />
                <span>{{ sourceLabels[source] || source }}</span>
              </label>
              <p v-if="!filteredSources.length" class="agent-source-empty">
                {{ ui('没有匹配的来源', 'No matching sources') }}
              </p>
            </div>
          </div>

          <span class="sr-only" role="status">{{
            stage === 'idle' ? '' : stageLabels[stage]
          }}</span>
          <div class="agent-composer" :data-running="isRunning">
            <textarea
              ref="inputElement"
              v-model="draft"
              rows="1"
              :placeholder="
                isRunning
                  ? stageLabels[stage]
                  : ui('继续追问…', turns.length ? 'Ask a follow-up…' : 'Ask a question…')
              "
              :disabled="isRunning"
              :aria-label="ui('向热点助手提问', 'Ask HotDay AI')"
              @keydown="handleComposerKeydown"
            ></textarea>
            <div class="agent-composer-actions">
              <button
                ref="sourceButtonElement"
                type="button"
                class="agent-source-button"
                :aria-expanded="sourcePickerOpen"
                @click="toggleSourcePicker"
              >
                <MagnifyingGlassIcon />
                <span>{{ sourceSummary }}</span>
                <ChevronDownIcon />
              </button>
              <button
                v-if="isRunning"
                type="button"
                class="agent-primary-action agent-stop"
                @click="stopGeneration"
              >
                <StopIcon />
                <span>{{ ui('停止', 'Stop') }}</span>
              </button>
              <button
                v-else
                type="button"
                class="agent-primary-action"
                :disabled="!canSend"
                :aria-label="ui('发送', 'Send')"
                @click="send"
              >
                <PaperAirplaneIcon />
              </button>
            </div>
          </div>
        </footer>
      </template>
    </dialog>
  </Transition>
</template>

<style scoped>
.agent-launcher {
  display: flex;
  flex-shrink: 0;
  align-items: center;
  gap: 8px;
  height: 40px;
  border: 1px solid #111;
  border-radius: 30px;
  background: #050505;
  color: #fff;
  padding: 0 16px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 14px;
  font-weight: 700;
  box-shadow: 0 3px 12px rgb(0 0 0 / 16%);
  transition:
    transform 160ms ease,
    box-shadow 160ms ease;
}

.agent-launcher:hover {
  transform: translateY(-2px);
  box-shadow: 0 5px 16px rgb(0 0 0 / 20%);
}

.agent-launcher svg {
  width: 24px;
  height: 24px;
}

.agent-panel[open] {
  display: flex;
}

.agent-panel {
  position: fixed;
  left: auto;
  margin: 0;
  padding: 0;
  height: auto;
  max-height: none;
  max-width: none;
  overscroll-behavior: contain;
  top: 24px;
  right: 24px;
  bottom: 24px;
  z-index: 80;
  width: min(460px, calc(100vw - 48px));
  min-width: 420px;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid #cfcfcf;
  border-radius: 10px;
  background: #fff;
  color: #111;
  box-shadow:
    0 22px 60px rgb(0 0 0 / 13%),
    0 3px 12px rgb(0 0 0 / 7%);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.agent-header {
  display: flex;
  min-height: 78px;
  align-items: center;
  gap: 12px;
  padding: 0 30px;
}

.agent-header h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 800;
}

.agent-header button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 0;
  background: transparent;
  color: inherit;
}

.agent-new-conversation {
  margin-left: auto;
  gap: 5px;
  padding: 8px;
  font-size: 13px;
}

.agent-new-conversation svg,
.agent-close svg,
.agent-mobile-back svg {
  width: 22px;
  height: 22px;
}

.agent-close {
  padding: 8px;
}

.agent-mobile-back {
  display: none !important;
}

.agent-context {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 0 28px 4px;
  border: 1px solid #dedede;
  border-radius: 7px;
  background: #fafafa;
  padding: 13px 15px;
}

.agent-context-body {
  min-width: 0;
  flex: 1;
}

.agent-context-remove {
  flex: 0 0 auto;
  border: 0;
  background: transparent;
  color: #888;
  padding: 2px;
  cursor: pointer;
}

.agent-context-remove svg {
  width: 16px;
  height: 16px;
}

.agent-context span {
  display: block;
  margin-bottom: 5px;
  color: #5d5d5d;
  font-size: 12px;
}

.agent-context a,
.agent-context strong {
  color: inherit;
  font-size: 16px;
  font-weight: 750;
  text-decoration: none;
}

.agent-conversation {
  min-height: 0;
  flex: 1;
  overflow-y: auto;
  padding: 18px 28px 32px;
  scroll-behavior: smooth;
}

.agent-empty {
  display: flex;
  min-height: 70%;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  color: #202020;
}

.agent-empty > svg {
  width: 34px;
  height: 34px;
  margin-bottom: 20px;
}

.agent-empty h3 {
  margin: 0 0 8px;
  font-size: 21px;
  font-weight: 800;
}

.agent-empty p {
  max-width: 360px;
  margin: 0 0 24px;
  color: #666;
  font-size: 14px;
  line-height: 1.7;
}

.agent-empty button {
  width: 100%;
  border: 0;
  border-top: 1px solid #ddd;
  background: transparent;
  padding: 13px 0;
  color: #222;
  text-align: left;
  font: inherit;
  font-size: 13px;
}

.agent-empty button:last-child {
  border-bottom: 1px solid #ddd;
}

.agent-turn + .agent-turn {
  margin-top: 38px;
  padding-top: 30px;
  border-top: 1px solid #ddd;
}

.agent-user-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 14px;
}

.agent-user-row p {
  margin: 0;
  border-radius: 18px;
  background: #f1f1f1;
  padding: 11px 15px;
  font-size: 14px;
  line-height: 1.5;
}

.agent-user-row time {
  color: #999;
  font-size: 11px;
}

.agent-steps {
  margin: 27px 0 24px;
  padding: 0;
  list-style: none;
}

.agent-steps li {
  position: relative;
  display: grid;
  grid-template-columns: 28px 1fr;
  align-items: center;
  gap: 9px;
  min-height: 48px;
  color: #a1a1a1;
  font-size: 14px;
}

.agent-steps li:not(:last-child)::after {
  position: absolute;
  top: 36px;
  bottom: -12px;
  left: 13px;
  border-left: 1px dashed #bbb;
  content: '';
}

.agent-steps li[data-state='active'],
.agent-steps li[data-state='complete'] {
  color: #111;
}

.agent-step-marker {
  display: flex;
  width: 24px;
  height: 24px;
  align-items: center;
  justify-content: center;
  border: 1px solid #c9c9c9;
  border-radius: 50%;
  background: #fff;
}

.agent-steps li[data-state='complete'] .agent-step-marker {
  border-color: #111;
  background: #111;
  color: #fff;
}

.agent-step-marker svg {
  width: 15px;
  height: 15px;
  stroke-width: 2.5;
}

.agent-spinner {
  width: 16px;
  height: 16px;
  border: 2px dotted #111;
  border-radius: 50%;
  animation: agent-spin 1s linear infinite;
}

.agent-execution {
  margin: -7px 0 24px 37px;
  border: 1px solid #dedede;
  border-radius: 7px;
  background: #fafafa;
}

.agent-execution-toggle {
  display: grid;
  width: 100%;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  border: 0;
  background: transparent;
  padding: 10px 12px;
  color: #222;
  text-align: left;
  font: inherit;
}

.agent-execution-symbol {
  font-size: 11px;
  font-weight: 800;
}

.agent-execution-title {
  display: flex;
  min-width: 0;
  align-items: baseline;
  gap: 9px;
}

.agent-execution-title strong {
  flex: 0 0 auto;
  font-size: 12px;
}

.agent-execution-title small {
  overflow: hidden;
  color: #777;
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-execution-toggle > svg {
  width: 16px;
  height: 16px;
  transition: transform 160ms ease;
}

.agent-execution-toggle > svg[data-open='true'] {
  transform: rotate(180deg);
}

.agent-execution-list {
  border-top: 1px solid #dedede;
  padding: 5px 12px 10px;
}

.agent-execution-item {
  display: grid;
  grid-template-columns: 20px minmax(0, 1fr);
  gap: 8px;
  padding: 9px 0;
}

.agent-execution-item + .agent-execution-item {
  border-top: 1px dashed #ddd;
}

.agent-execution-marker {
  display: flex;
  width: 18px;
  height: 18px;
  align-items: center;
  justify-content: center;
  margin-top: 1px;
  border: 1px solid #bbb;
  border-radius: 50%;
  color: #555;
  font-size: 11px;
}

.agent-execution-marker svg {
  width: 12px;
  height: 12px;
  stroke-width: 2.5;
}

.agent-execution-marker .agent-spinner {
  width: 11px;
  height: 11px;
  border-width: 1.5px;
}

.agent-execution-item > div {
  min-width: 0;
}

.agent-execution-item strong {
  display: block;
  font-size: 12px;
  line-height: 1.5;
}

.agent-execution-item p {
  margin: 4px 0 0;
  color: #555;
  font-family: inherit;
  font-size: 11px;
  line-height: 1.55;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.agent-execution-item small {
  display: block;
  margin-top: 4px;
  color: #777;
  font-size: 10px;
}

.agent-execution-item[data-status='failed'] .agent-execution-marker {
  border-color: #b42318;
  color: #b42318;
}

.agent-answer {
  position: relative;
  margin-top: 24px;
  padding: 0 4px;
}

.agent-answer-markdown {
  overflow-wrap: anywhere;
  font-size: 15px;
  line-height: 1.88;
}

.agent-answer-markdown :deep(p) {
  margin: 0 0 14px;
}

.agent-answer-markdown :deep(p:last-child) {
  margin-bottom: 0;
}

.agent-answer-markdown :deep(h1),
.agent-answer-markdown :deep(h2),
.agent-answer-markdown :deep(h3) {
  margin: 24px 0 9px;
  font-weight: 800;
  line-height: 1.4;
}

.agent-answer-markdown :deep(h1) {
  font-size: 19px;
}

.agent-answer-markdown :deep(h2) {
  font-size: 17px;
}

.agent-answer-markdown :deep(h3) {
  font-size: 15px;
}

.agent-answer-markdown :deep(ul),
.agent-answer-markdown :deep(ol) {
  margin: 10px 0 16px;
  padding-left: 22px;
}

.agent-answer-markdown :deep(li) {
  margin: 5px 0;
}

.agent-answer-markdown :deep(blockquote) {
  margin: 14px 0;
  border-left: 2px solid #111;
  padding-left: 12px;
  color: #444;
}

.agent-answer-markdown :deep(a) {
  color: inherit;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.agent-answer-markdown :deep(table) {
  display: block;
  width: 100%;
  overflow-x: auto;
  border-collapse: collapse;
  font-size: 12px;
}

.agent-answer-markdown :deep(th),
.agent-answer-markdown :deep(td) {
  border-bottom: 1px solid #d8d8d8;
  padding: 7px 8px;
  text-align: left;
}

.agent-answer-markdown :deep(hr) {
  margin: 22px 0;
  border: 0;
  border-top: 1px solid #ddd;
}

.agent-cursor {
  display: inline-block;
  width: 2px;
  height: 1.1em;
  margin-left: 3px;
  background: currentColor;
  vertical-align: -2px;
  animation: agent-blink 850ms steps(1) infinite;
}

.agent-feedback {
  display: flex;
  gap: 8px;
  margin-top: 14px;
}

.agent-feedback button {
  display: inline-flex;
  width: 30px;
  height: 30px;
  align-items: center;
  justify-content: center;
  border: 1px solid #d1d1d1;
  border-radius: 6px;
  background: #fff;
  color: #777;
  cursor: pointer;
}

.agent-feedback button[aria-pressed='true'] {
  border-color: #111;
  background: #111;
  color: #fff;
}

.agent-feedback svg {
  width: 15px;
  height: 15px;
}

.agent-live-status {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-top: 18px;
  color: #555;
  font-size: 12px;
}

.agent-live-status .agent-spinner {
  width: 15px;
  height: 15px;
  flex: 0 0 auto;
}

.agent-citations {
  margin-top: 35px;
}

.agent-citation-heading {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 9px;
}

.agent-citation-heading strong {
  flex: 0 0 auto;
  font-size: 14px;
}

.agent-citation-heading span {
  height: 1px;
  flex: 1;
  background: #ddd;
}

.agent-citation {
  display: grid;
  grid-template-columns: 98px minmax(0, 1fr);
  gap: 12px;
  border-bottom: 1px solid #ddd;
  padding: 12px 0;
  color: inherit;
  text-decoration: none;
}

.agent-citation strong,
.agent-citation span {
  font-size: 12px;
  line-height: 1.5;
}

.agent-citation span {
  color: #444;
}

.agent-error {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  margin-top: 22px;
  border-left: 2px solid #b42318;
  padding: 2px 0 2px 13px;
  color: #7a201a;
  font-size: 12px;
}

.agent-error button {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-top: 6px;
  border: 1px solid currentColor;
  background: transparent;
  padding: 6px 9px;
  color: inherit;
  font: inherit;
}

.agent-error button svg {
  width: 15px;
  height: 15px;
}

.agent-stopped {
  margin-top: 18px;
  color: #666;
  font-size: 12px;
}

.agent-warning {
  margin-top: 16px;
  border-left: 2px solid #b45309;
  padding: 2px 0 2px 13px;
  color: #92400e;
  font-size: 12px;
}

.agent-composer-wrap {
  position: relative;
  border-top: 1px solid #ddd;
  background: #fff;
  padding: 16px 20px 20px;
}

.agent-composer {
  border: 1px solid #191919;
  border-radius: 8px;
  background: #fff;
  padding: 10px;
  box-shadow: 0 2px 10px rgb(0 0 0 / 4%);
}

.agent-composer textarea {
  display: block;
  width: 100%;
  min-height: 46px;
  max-height: 132px;
  resize: none;
  border: 0;
  outline: 0;
  background: transparent;
  color: #111;
  padding: 2px 3px 8px;
  font:
    14px/1.55 ui-monospace,
    SFMono-Regular,
    Menlo,
    Monaco,
    Consolas,
    monospace;
}

.agent-composer textarea::placeholder {
  color: #aaa;
}

.agent-composer-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.agent-source-button {
  display: inline-flex;
  min-width: 0;
  align-items: center;
  gap: 6px;
  border: 0;
  background: transparent;
  color: #444;
  padding: 7px 4px;
  font:
    12px ui-monospace,
    SFMono-Regular,
    Menlo,
    Monaco,
    Consolas,
    monospace;
}

.agent-source-button svg {
  width: 16px;
  height: 16px;
  flex: 0 0 auto;
}

.agent-source-button svg:last-child {
  width: 13px;
  height: 13px;
}

.agent-primary-action {
  display: inline-flex;
  width: 42px;
  height: 42px;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  border: 1px solid #050505;
  border-radius: 50%;
  background: #050505;
  color: #fff;
}

.agent-primary-action:disabled {
  border-color: #d1d1d1;
  background: #e6e6e6;
  color: #999;
}

.agent-primary-action svg {
  width: 19px;
  height: 19px;
}

.agent-stop {
  width: auto;
  border-radius: 6px;
  padding: 0 13px;
  gap: 6px;
  background: #fff;
  color: #111;
  font:
    13px ui-monospace,
    SFMono-Regular,
    Menlo,
    Monaco,
    Consolas,
    monospace;
}

.agent-stop svg {
  width: 16px;
  height: 16px;
}

.agent-source-picker {
  position: absolute;
  right: 20px;
  bottom: calc(100% + 8px);
  left: 20px;
  border: 1px solid #bbb;
  border-radius: 8px;
  background: #fff;
  box-shadow: 0 16px 44px rgb(0 0 0 / 14%);
  padding: 14px;
}

.agent-source-picker header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.agent-source-picker header strong {
  font-size: 13px;
}

.agent-source-picker header button {
  border: 0;
  background: transparent;
  color: #555;
  font:
    11px ui-monospace,
    SFMono-Regular,
    Menlo,
    Monaco,
    Consolas,
    monospace;
  text-decoration: underline;
}

.agent-source-search {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  border: 1px solid #d1d1d1;
  border-radius: 6px;
  padding: 0 9px;
}

.agent-source-search svg {
  width: 15px;
  height: 15px;
  flex: 0 0 auto;
  color: #777;
}

.agent-source-search input {
  width: 100%;
  height: 34px;
  border: 0;
  outline: 0;
  background: transparent;
  color: inherit;
  font:
    12px ui-monospace,
    SFMono-Regular,
    Menlo,
    Monaco,
    Consolas,
    monospace;
}

.agent-source-search input::placeholder {
  color: #999;
}

.agent-source-list {
  display: grid;
  max-height: 220px;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 12px;
  overflow-y: auto;
}

.agent-source-list label {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 7px;
  padding: 4px 0;
  font-size: 11px;
}

.agent-source-list input {
  accent-color: #111;
}

.agent-source-list span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-source-empty {
  grid-column: 1 / -1;
  margin: 12px 0;
  color: #777;
  text-align: center;
  font-size: 11px;
}

.agent-source-error {
  margin: 0;
  color: #9b2c24;
  font-size: 12px;
}

.agent-panel-enter-active,
.agent-panel-leave-active {
  transition: transform 220ms ease;
}

.agent-panel-enter-from,
.agent-panel-leave-to {
  transform: translateX(100%);
}

:global(.dark) .agent-panel,
:global(.dark) .agent-composer-wrap,
:global(.dark) .agent-composer,
:global(.dark) .agent-source-picker {
  border-color: #4b5563;
  background: #111827;
  color: #f3f4f6;
}

:global(.dark) .agent-source-search {
  border-color: #4b5563;
}

:global(.dark) .agent-context,
:global(.dark) .agent-user-row p {
  border-color: #4b5563;
  background: #1f2937;
}

:global(.dark) .agent-composer textarea,
:global(.dark) .agent-source-button,
:global(.dark) .agent-citation span {
  color: #e5e7eb;
}

:global(.dark) .agent-step-marker {
  border-color: #6b7280;
  background: #111827;
}

:global(.dark) .agent-steps li[data-state='complete'] .agent-step-marker {
  border-color: #f9fafb;
  background: #f9fafb;
  color: #111827;
}

:global(.dark) .agent-citation,
:global(.dark) .agent-citation-heading span,
:global(.dark) .agent-composer-wrap,
:global(.dark) .agent-empty button {
  border-color: #4b5563;
}

:global(.dark) .agent-context-remove {
  color: #9ca3af;
}

:global(.dark) .agent-feedback button {
  border-color: #4b5563;
  background: #1f2937;
  color: #9ca3af;
}

:global(.dark) .agent-feedback button[aria-pressed='true'] {
  border-color: #f9fafb;
  background: #f9fafb;
  color: #111827;
}

@keyframes agent-spin {
  to {
    transform: rotate(360deg);
  }
}

@keyframes agent-blink {
  50% {
    opacity: 0;
  }
}

@media (max-width: 760px) {
  .agent-launcher {
    width: 40px;
    justify-content: center;
    padding: 0;
  }

  .agent-launcher span {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0 0 0 0);
  }

  .agent-panel {
    inset: 0;
    width: 100%;
    min-width: 0;
    border: 0;
    border-radius: 0;
    box-shadow: none;
  }

  .agent-header {
    min-height: 74px;
    padding: 0 18px;
  }

  .agent-header h2 {
    flex: 1;
    text-align: center;
  }

  .agent-mobile-back {
    display: inline-flex !important;
  }

  .agent-new-conversation {
    margin-left: 0;
  }

  .agent-new-conversation svg,
  .agent-close {
    display: none !important;
  }

  .agent-context {
    margin: 4px 20px 0;
  }

  .agent-conversation {
    padding: 20px 22px 30px;
  }

  .agent-user-row {
    grid-template-columns: minmax(0, 1fr);
  }

  .agent-user-row time {
    display: none;
  }

  .agent-answer-markdown {
    font-size: 16px;
    line-height: 1.9;
  }

  .agent-composer-wrap {
    padding: 12px 14px max(14px, env(safe-area-inset-bottom));
  }

  .agent-source-picker {
    right: 14px;
    left: 14px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .agent-launcher,
  .agent-panel-enter-active,
  .agent-panel-leave-active {
    transition: none;
  }

  .agent-spinner,
  .agent-cursor {
    animation: none;
  }
}
</style>

<style>
/* The full-height desk floats over the reader without changing its grid. */
.ed-assistant.agent-panel {
  -webkit-font-smoothing: antialiased;
  --surface: #fffefc;
  --wash: #f0eee8;
  --rhythm: 22px;
  --block: 36px;
  --desk: clamp(374px, 42vw, 496px);
  inset: 0 0 0 auto;
  width: var(--desk);
  min-width: 0;
  height: 100dvh;
  padding: 30px 32px;
  border: 0;
  border-left: 1px solid var(--rule);
  box-shadow: none;
  border-radius: 0;
  background: var(--surface);
  color: var(--ink);
  font:
    400 16px/26px 'Noto Sans SC',
    sans-serif;
  overflow-wrap: anywhere;
}
.dark .ed-assistant {
  --ink: #f4f1ea;
  --surface: #242422;
  --rule: #403f3b;
  --wash: #33332e;
  --paper: #181917;
  --muted: #bdb9b1;
  --accent: #ff927a;
  --grey: #aba89f;
}
.ed-assistant img {
  flex: none;
}
.ed-assistant button:focus-visible {
  outline: 2px solid var(--accent);
}
.ed-assistant button:focus-visible,
.ed-assistant a:focus-visible {
  border-radius: 3px;
}
.ed-assistant .ed-heading button::before,
.ed-assistant .ed-feedback button::before,
.ed-assistant .ed-send::before {
  content: '';
  position: absolute;
  inset: -3px;
}
.ed-assistant .ed-send::before {
  inset: -5px;
}
.ed-assistant .ed-source-list input {
  cursor: pointer;
}
.ed-assistant .ed-back::before {
  inset: 0 -7px 0 -12px;
}
.ed-assistant .ed-close::before {
  inset: 0 -10px 0 -4px;
}
.ed-assistant .ed-composer textarea:focus-visible,
.ed-assistant .ed-search input:focus-visible {
  caret-color: var(--accent);
}
.ed-assistant .ed-turn + .ed-turn {
  border-top: 1px solid var(--rule);
}
.ed-assistant .ed-topic-line {
  height: auto;
  min-height: 24px;
}
.ed-assistant .ed-topic-line button {
  height: 24px;
  padding: 4px 10px;
}
.ed-assistant .ed-topic-line span {
  min-width: 0;
}
.ed-assistant .ed-error + p {
  word-break: break-word;
}
.ed-assistant .ed-source-list label {
  min-height: 44px;
  height: auto;
}
.dark .ed-assistant .ed-progress img,
.dark .ed-assistant .ed-search img,
.dark .ed-assistant .ed-topic-line img {
  filter: brightness(1.8);
}

.ed-assistant img.ed-night,
.dark .ed-assistant img:has(+ .ed-night) {
  display: none;
}
.dark .ed-assistant img.ed-night {
  display: block;
}
.ed-assistant button,
.ed-assistant a {
  transition: color 140ms;
}
.ed-assistant button:hover:not(:disabled),
.ed-assistant a:hover {
  color: var(--accent);
}
.ed-assistant button {
  position: relative;
  text-align: left;
}
.ed-assistant button:focus-visible,
.ed-assistant a:focus-visible {
  outline-offset: -1px;
}
.ed-assistant h3 {
  font: 700 20px/30px var(--serif);
}
.ed-heading,
.ed-heading button,
.ed-intro button,
.ed-topic-line,
.ed-progress li,
.ed-toggle,
.ed-error,
.ed-feedback,
.ed-picker,
.ed-send,
.ed-composer > div,
.ed-sources header,
.ed-source-list label,
.ed-search,
.ed-citations a,
.ed-citations small {
  display: flex;
  align-items: center;
}
.ed-heading {
  flex-shrink: 0;
  height: 49px;
  gap: 8px;
  color: var(--muted);
  border-bottom: 1px solid var(--rule);
  font-size: 14px;
  line-height: 22px;
}
.ed-heading h2 {
  font: 900 23px/34px var(--serif);
  color: var(--ink);
  margin-right: auto;
}
.ed-heading button {
  height: 44px;
  gap: 8px;
}
.ed-heading .ed-back {
  display: none;
}
.ed-scroll {
  min-height: 0;
  flex: 1;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
}
.ed-intro,
.ed-turn,
.ed-topic,
.ed-progress,
.ed-citations,
.ed-sources,
.ed-foot,
.ed-composer,
.ed-log {
  display: flex;
  flex-direction: column;
}
.ed-intro,
.ed-turn,
.ed-topic {
  gap: var(--rhythm);
  padding-block: var(--block);
}
.ed-intro {
  padding-top: 100px;
}
.ed-intro h3 {
  font: 900 31px/46px var(--serif);
}
.ed-intro p,
.ed-topic p,
.ed-turn > p:not(.ed-question) {
  color: var(--muted);
}
.ed-topic p,
.ed-turn > p:not(.ed-question) {
  font-size: 15px;
  line-height: 24px;
}
.ed-intro > div {
  border-bottom: 1px solid var(--rule);
}
.ed-intro button {
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  min-height: 53px;
  border-top: 1px solid var(--rule);
}
.ed-topic > div,
.ed-question,
.ed-log {
  background: var(--wash);
  border-radius: 8px;
  padding: 14px 16px;
}
.ed-topic > div {
  padding-block: 16px;
}
.ed-topic-line {
  height: 24px;
  gap: 8px;
  justify-content: space-between;
  color: var(--accent);
  font-size: 14px;
  line-height: 22px;
  white-space: pre-wrap;
  margin-bottom: 8px;
}
.ed-topic-line button {
  padding: 10px;
  margin-right: -10px;
}
.ed-topic strong,
.ed-topic a {
  font-weight: 500;
}
.ed-progress,
.ed-progress ol {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.ed-progress li {
  height: 34px;
  gap: 12px;
  color: var(--muted);
  font-size: 15px;
  line-height: 24px;
}
.ed-progress li span {
  color: var(--grey);
  font-size: 14px;
  line-height: 22px;
}
.ed-progress li[aria-current],
.ed-progress li[aria-current] span {
  color: var(--accent);
}
.ed-turn hr {
  border-color: var(--rule);
}
.ed-outline {
  align-self: start;
  padding-inline: 18px;
  border: 1px solid var(--rule);
  border-radius: 6px;
  height: 42px;
  flex: none;
  font-size: 15px;
  line-height: 24px;
}
.ed-error {
  min-height: 36px;
  gap: 10px;
}
.ed-toggle {
  height: 24px;
  color: var(--muted);
  gap: 8px;
  font-size: 14px;
  line-height: 22px;
}
.ed-toggle > span:not(.ed-icon) {
  margin-inline: 7px;
}
.ed-toggle[aria-expanded='true'] .ed-icon:last-child {
  transform: rotate(180deg);
}
.ed-log {
  margin-top: 12px;
  gap: 12px;
  font-size: 14px;
  line-height: 22px;
}
.ed-log p,
.ed-question {
  white-space: pre-wrap;
}
.ed-answer {
  overflow-x: auto;
}
.ed-answer > :not(:first-child) {
  margin-top: var(--rhythm);
}
.ed-answer :is(h1, h2, h3, h4, h5, h6) {
  font: 700 20px/30px var(--serif);
}
.ed-answer :is(ul, ol) {
  padding-left: 20px;
  list-style: revert;
}
.ed-answer :is(th, td) {
  padding: 8px;
  border: 1px solid var(--rule);
}
.ed-answer pre {
  white-space: pre-wrap;
}
.ed-answer a,
.ed-citations b {
  color: var(--accent);
  font-size: 14px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.ed-answer a {
  display: inline-block;
  min-width: 26px;
  text-align: center;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.ed-citations {
  gap: 10px;
}
.ed-citations h4 {
  font-size: 14px;
  line-height: 22px;
  color: var(--muted);
  border-bottom: 1px solid var(--rule);
  padding-bottom: 10px;
}
.ed-citations a {
  justify-content: space-between;
  min-height: 32px;
  gap: 12px;
  font-size: 15px;
  line-height: 24px;
}
.ed-citations small {
  flex: none;
  gap: 8px;
  color: var(--muted);
  font-size: 14px;
  line-height: 22px;
  max-width: 44%;
}
.ed-feedback {
  height: 26px;
  gap: 14px;
}
.ed-feedback button {
  padding-block: 10px;
}
.ed-feedback button[aria-pressed='true'] {
  background: var(--wash);
  border-radius: 4px;
  box-shadow: 0 0 0 4px var(--wash);
}
.ed-foot {
  position: relative;
  flex: none;
  gap: 8px;
}
.ed-foot > p {
  color: var(--muted);
  font-size: 13px;
  line-height: 20px;
  text-align: center;
}
.ed-composer,
.ed-sources {
  border: 1px solid var(--rule);
  border-radius: 10px;
  background: var(--surface);
  font-size: 15px;
  line-height: 24px;
}
.ed-composer {
  padding: 14px 16px;
  gap: 16px;
}
.ed-composer > div,
.ed-sources header,
.ed-source-list label {
  justify-content: space-between;
}
.ed-composer > div {
  height: 36px;
}
.ed-composer textarea,
.ed-search input {
  width: 100%;
  color: inherit;
  background: transparent;
  resize: none;
  outline: 0;
  border: 0;
  padding: 0;
}
.ed-composer textarea {
  height: 24px;
  max-height: 108px;
  field-sizing: content;
  min-height: 24px;
  display: block;
}
@supports (field-sizing: content) {
  .ed-composer textarea {
    height: auto;
  }
}
.ed-composer textarea::placeholder,
.ed-search input::placeholder {
  color: var(--grey);
  opacity: 1;
}
.ed-composer textarea:focus-visible,
.ed-search input:focus-visible {
  box-shadow: none;
}
.ed-picker {
  height: 40px;
  gap: 6px;
  color: var(--muted);
  font-size: 14px;
  line-height: 22px;
  white-space: pre-wrap;
}
.ed-send {
  border-radius: 50%;
  width: 34px;
  height: 34px;
  background: var(--ink);
  justify-content: center;
}
.ed-send:disabled {
  cursor: default;
}
.ed-sources {
  position: absolute;
  inset: auto 0 calc(100% + 16px);
  padding: 18px;
  gap: 12px;
  max-height: calc(100dvh - 266px);
  overflow: auto;
  overscroll-behavior: contain;
  z-index: 1;
}
.ed-sources header button {
  color: var(--accent);
}
.ed-search {
  background: var(--wash);
  gap: 8px;
  padding-inline: 12px;
  min-height: 42px;
  border-radius: 6px;
}
.ed-search input {
  height: 42px;
  min-width: 0;
}
.ed-source-list {
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: none;
  height: 265px;
}
.ed-source-list label {
  height: 44px;
  gap: 10px;
  cursor: pointer;
}
.ed-source-list label:first-child {
  height: 45px;
  border-bottom: 1px solid var(--rule);
}
.ed-source-list input {
  appearance: none;
  background: none;
  border: 1px solid var(--grey);
  width: 18px;
  height: 18px;
  border-radius: 4px;
  flex: none;
}
.ed-source-list input:checked {
  background: #ac321d url('./agent-art/checked.svg') center no-repeat;
  border-color: #ac321d;
}
@media (max-width: 760px) {
  .ed-composer textarea,
  .ed-search input {
    font-size: 16px;
  }
  .ed-assistant.agent-panel {
    --rhythm: 18px;
    --block: 24px;
    inset: 0;
    width: 100%;
    border: 0;
    background: var(--paper);
    padding: 16px 20px max(16px, env(safe-area-inset-bottom));
  }
  .ed-heading {
    gap: 10px;
  }
  .ed-heading h2 {
    font: 700 20px/30px var(--serif);
  }
  .ed-heading .ed-back {
    display: flex;
  }
  .ed-heading .ed-close {
    display: none;
  }
  .ed-intro {
    padding-top: 96px;
  }
  .ed-intro h3 {
    font-size: 23px;
    line-height: 34px;
  }
  .ed-intro button {
    min-height: 63px;
  }
}
@media (max-height: 615px) {
  .ed-intro {
    padding-top: 18px;
  }
  .ed-sources {
    max-height: calc(100dvh - 168px);
    padding: 10px;
    gap: 5px;
  }
  .ed-source-list {
    flex: none;
    max-height: none;
  }
}
@media (min-width: 761px) {
  .ed-assistant.agent-panel {
    box-shadow: -12px 0 32px rgb(25 24 21 / 10%);
  }
}
@media (prefers-reduced-motion: no-preference) {
  .ed-assistant.agent-panel-enter-active {
    transition: transform 210ms cubic-bezier(0.2, 0.75, 0.3, 1);
  }
  .ed-assistant.agent-panel-leave-active {
    transition: transform 160ms ease-in;
    pointer-events: none;
  }
  .ed-assistant.agent-panel-enter-from,
  .ed-assistant.agent-panel-leave-to {
    transform: translateX(calc(100% + 48px));
  }
}
@media (prefers-reduced-motion: reduce) {
  .ed-assistant.agent-panel {
    transition: none;
  }
}
</style>
