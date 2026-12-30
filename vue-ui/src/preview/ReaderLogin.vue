<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import type { Offer } from './checkout'
import { useReaderTask, type MailChallenge } from './newsletter'
import { accountRequest, pendingLogin, setSession, type Account } from './readerAccount'
import { useReaderText } from './readerText'

const props = defineProps<{ plan?: Offer }>()
const emit = defineEmits<{ signedIn: [] }>()
const { en, text } = useReaderText()
const { run, busy, error, message, limit } = useReaderTask()
const ticket = pendingLogin
if (ticket.value && Date.now() - ticket.value.sentAt >= 600_000) ticket.value = undefined
const email = ref(ticket.value?.address ?? '')
const code = ref('')
const editing = ref(false)
const resent = ref(false)
const challenge = ref<MailChallenge>()
const retryChallenge = ref(false)
const answer = ref('')
const emailField = ref<HTMLInputElement>()
const answerField = ref<HTMLInputElement>()
const codeField = ref<HTMLInputElement>()
const verifying = ref(false)
const exhausted = computed(() => (ticket.value?.failures ?? 0) >= 5)
const address = computed(() => email.value.trim().toLowerCase())
const sameAddress = computed(() => !!ticket.value && address.value === ticket.value.address)
const enteringCode = computed(() => sameAddress.value && !editing.value)
const deadline = ref(0)
const waitAddress = ref('')
const seconds = ref(0)
const waiting = computed(
  () => seconds.value > 0 && (!waitAddress.value || waitAddress.value === address.value),
)

const intro = computed(() => {
  if (props.plan === 'sample')
    return text('登录后可确认领取免费样刊。', 'Sign in to continue to your free sample.')
  if (props.plan) {
    const period = props.plan === 'year' ? text('年付', 'annual') : text('月付', 'monthly')
    return text(
      '登录后继续查看 Pro ' + period + '方案。登录不会开通会员或扣款。',
      'Sign in to review your ' +
        period +
        ' Pro plan. You’ll confirm separately before subscribing.',
    )
  }
  return text(
    '用邮箱验证码登录，查看和管理订阅。',
    'Sign in with an email code to view and manage your subscription.',
  )
})
const retryText = computed(() => {
  const n = seconds.value
  if (n > 60)
    return text(Math.ceil(n / 60) + ' 分钟后重试', 'Retry in ' + Math.ceil(n / 60) + ' min')
  return enteringCode.value
    ? text(n + ' 秒后可重发', 'Resend in ' + n + 's')
    : text(n + ' 秒后重试', 'Retry in ' + n + 's')
})
const warning = computed(() => {
  if (error.value === null) return ''
  if (verifying.value && error.value === 400) {
    return exhausted.value
      ? text('已达到尝试次数上限，请重新获取验证码。', 'Too many attempts. Request a new code.')
      : text(
          '验证码有误或已过期，请核对最新邮件或重新获取。',
          'Invalid or expired code. Check the latest email or request a new code.',
        )
  }
  if (limit.value && limit.value.detail !== 'challenge_required') {
    if (!waiting.value) return ''
    if (limit.value.detail === 'mail_budget_exhausted')
      return text('今天的邮件发送额度已用完。', 'The daily email limit has been reached.')
    if (limit.value.detail === 'mail_cooldown')
      return text('刚刚已申请过邮件，请稍候。', 'You just requested an email. Please wait.')
  }
  return message(
    verifying.value
      ? text('请输入 6 位数字。', 'Enter six digits.')
      : text('请检查邮箱地址。', 'Check the email address.'),
  )
})

function waitForRetry(duration: number, recipient = '') {
  waitAddress.value = recipient
  seconds.value = duration
  deadline.value = Date.now() + duration * 1000
}
watch(deadline, (end, _, cleanup) => {
  const timer = window.setInterval(() => {
    seconds.value = Math.max(0, Math.ceil((end - Date.now()) / 1000))
    if (!seconds.value) window.clearInterval(timer)
  }, 1000)
  cleanup(() => window.clearInterval(timer))
})

function clearChallenge() {
  answer.value = ''
  challenge.value = undefined
  retryChallenge.value = false
}
watch(address, () => {
  clearChallenge()
  error.value = null
  code.value = ''
})
onMounted(async () => {
  if (ticket.value) {
    const remaining = Math.ceil((ticket.value.sentAt + 60000 - Date.now()) / 1000)
    if (remaining > 0) waitForRetry(remaining, ticket.value.address)
  }
  await nextTick()
  const target = enteringCode.value ? codeField.value : emailField.value
  target?.focus({ preventScroll: true })
})

async function switchStep(edit: boolean) {
  clearChallenge()
  editing.value = edit
  error.value = null
  code.value = ''
  await nextTick()
  const target = edit ? emailField.value : codeField.value
  target?.focus()
  target?.select()
}

async function send() {
  if (busy.value || waiting.value) return
  verifying.value = false
  const recipient = address.value
  await run(async () => {
    const result = await accountRequest<{ request: string }>('start', {
      email: recipient,
      lang: en.value ? 'en' : 'zh',
      ...(challenge.value && {
        challenge_id: challenge.value.id,
        challenge_answer: answer.value.trim(),
      }),
    })
    resent.value = sameAddress.value
    ticket.value = { id: result.request, address: recipient, failures: 0, sentAt: Date.now() }
    waitForRetry(60, recipient)
  })
  if (error.value === null) return switchStep(false)
  const rule = limit.value
  if (!rule) return
  if (rule.detail !== 'challenge_required') {
    clearChallenge()
    waitForRetry(rule.retry_after, rule.detail === 'mail_cooldown' ? recipient : '')
    return
  }
  error.value = null
  editing.value = true
  retryChallenge.value = !!challenge.value
  challenge.value = rule.challenge
  answer.value = ''
  await nextTick()
  answerField.value?.focus()
}

async function verify() {
  const current = ticket.value
  if (
    busy.value ||
    !current ||
    !enteringCode.value ||
    exhausted.value ||
    !/^[0-9]{6}$/.test(code.value)
  )
    return
  verifying.value = true
  await run(async () => {
    const account = await accountRequest<Account>('verify', {
      request: current.id,
      code: code.value,
    })
    setSession(account)
    emit('signedIn')
  })
  if (error.value === 400) {
    if (ticket.value?.id === current.id)
      ticket.value = { ...current, failures: current.failures + 1 }
    code.value = ''
    await nextTick()
    codeField.value?.focus()
  }
}
</script>

<template>
  <form
    class="reader-login"
    aria-labelledby="login-title"
    :aria-busy="busy"
    @submit.prevent="enteringCode ? verify() : send()"
  >
    <div>
      <h2 id="login-title">
        {{
          enteringCode
            ? text('输入验证码', 'Enter your code')
            : text('登录 HotDay', 'Sign in to HotDay')
        }}
      </h2>
      <p v-if="enteringCode && ticket" id="login-destination" class="caption" role="status">
        {{
          resent
            ? text('新验证码已发送至 ', 'New code sent to ')
            : text('验证码已发送至 ', 'Code sent to ')
        }}<bdi>{{ ticket.address }}</bdi
        >{{ text('，10 分钟内有效。', '. It expires in 10 minutes.') }}
      </p>
      <p v-else class="caption">{{ intro }}</p>
    </div>
    <template v-if="enteringCode">
      <label for="login-code">
        {{ text('6 位验证码', 'Six-digit code') }}
        <input
          id="login-code"
          ref="codeField"
          v-model.trim="code"
          class="digits"
          type="text"
          name="code"
          inputmode="numeric"
          autocomplete="one-time-code"
          pattern="[0-9]{6}"
          maxlength="6"
          required
          :readonly="busy || exhausted"
          :aria-describedby="warning ? 'login-destination login-error' : 'login-destination'"
          :aria-invalid="verifying && error === 400"
          @input="error = null"
        />
      </label>
    </template>
    <template v-else>
      <label for="login-email">
        {{ text('邮箱地址', 'Email address') }}
        <input
          id="login-email"
          ref="emailField"
          v-model.trim="email"
          type="email"
          name="email"
          autocomplete="email"
          autocapitalize="none"
          :spellcheck="false"
          required
          maxlength="254"
          :readonly="busy"
          :aria-invalid="error === 422"
          :aria-describedby="warning ? 'login-error' : undefined"
        />
      </label>
      <label v-if="challenge" for="mail-answer">
        {{ retryChallenge ? text('请重新验证', 'Try again') : text('请完成验证', 'Please verify') }}
        · <bdi>{{ challenge.question }}</bdi>
        <input
          id="mail-answer"
          ref="answerField"
          v-model="answer"
          name="challenge_answer"
          type="text"
          inputmode="numeric"
          pattern="[0-9]+"
          autocomplete="off"
          maxlength="8"
          required
          :readonly="busy"
          :aria-describedby="warning ? 'login-error' : undefined"
        />
      </label>
    </template>
    <p v-if="warning" id="login-error" class="caption accent" role="alert">{{ warning }}</p>
    <template v-if="enteringCode">
      <button
        type="submit"
        class="primary"
        data-action="login-verify"
        :disabled="busy || exhausted"
      >
        {{ busy && verifying ? text('登录中…', 'Signing in…') : text('登录 →', 'Sign in →') }}
      </button>
      <div class="row spread caption">
        <button type="button" data-action="login-edit" :disabled="busy" @click="switchStep(true)">
          {{ text('更换邮箱', 'Change email') }}
        </button>
        <button type="button" data-action="login-resend" :disabled="busy || waiting" @click="send">
          {{
            busy && !verifying
              ? text('发送中…', 'Sending…')
              : waiting
                ? retryText
                : text('重新发送', 'Resend code')
          }}
        </button>
      </div>
    </template>
    <template v-else>
      <button type="submit" class="primary" data-action="login-send" :disabled="busy || waiting">
        {{
          busy
            ? text('发送中…', 'Sending…')
            : waiting
              ? retryText
              : text('发送验证码 →', 'Send code →')
        }}
      </button>
      <button
        v-if="sameAddress && !exhausted"
        type="button"
        class="caption"
        data-action="login-back"
        :disabled="busy"
        @click="switchStep(false)"
      >
        {{ text('已收到验证码？继续登录', 'Already have a code? Continue') }}
      </button>
    </template>
  </form>
</template>

<style scoped>
.reader-login {
  width: min(100%, 420px);
  margin-inline: auto;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 20px;
}
h2 {
  color: var(--headline);
  font: 700 clamp(24px, 4vw, 32px) / 1.35 var(--serif);
  margin-bottom: 8px;
}
bdi {
  color: var(--ink);
  overflow-wrap: anywhere;
}
label {
  font-weight: 600;
}
input {
  font-weight: 400;
}
.reader-login .digits {
  letter-spacing: 0.32em;
  font-size: 22px;
  font-variant-numeric: tabular-nums;
  text-align: center;
}
.reader-login .accent {
  color: var(--accent);
}
button {
  min-height: 44px;
}
.reader-login .row {
  gap: 0 14px;
  margin-top: -10px;
}
</style>
