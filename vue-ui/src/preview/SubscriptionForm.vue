<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import SubscriptionPlans from './SubscriptionPlans.vue'
import { paidPlan, useOffers, type Offer } from './checkout'
import IssueCover from './IssueCover.vue'
import ReaderPreferences from './ReaderPreferences.vue'
import { useReaderText } from './readerText'
import {
  pilot,
  pressRequest,
  useIssueText,
  useReaderTask,
  type Resource,
  type Issue,
  type MailChallenge,
  type Preferences,
} from './newsletter'

const props = defineProps<{ latest: Resource<Issue>; recover: boolean }>()
const emit = defineEmits<{ navigate: [path: string]; retry: [] }>()
const { en, text } = useReaderText()
const { stamp, count } = useIssueText()
const { busy, run, error, message, limit } = useReaderTask()
const choice = ref<Offer>()
const { prices, unavailable, load, name } = useOffers()
const chooser = ref<HTMLElement>()
onMounted(() => {
  if (pilot && !props.recover) void load()
})
async function choose(plan?: Offer) {
  pending.value = false
  choice.value = plan
  error.value = null
  challenge.value = undefined
  solution.value = ''
  await nextTick()
  window.scrollTo(0, 0)
  if (plan) input.value?.focus({ preventScroll: true })
  else chooser.value?.focus({ preventScroll: true })
}
const email = ref('')
const input = ref<HTMLInputElement>()
const prefs = ref<Preferences>({ slot: 'both', format: 'light', weekdays: false })
const pending = ref(false)
const resent = ref(false)
const correction = ref<string>()
const answer = ref<HTMLElement>()
const challenge = ref<MailChallenge>()
const solution = ref('')
const solutionInput = ref<HTMLInputElement>()
const retryChallenge = ref(false)
const seconds = ref(0)
const waitingFor = ref('')
const waiting = computed(
  () => seconds.value > 0 && (!waitingFor.value || waitingFor.value === email.value.toLowerCase()),
)
const countdown = computed(() => {
  const s = seconds.value
  if (pending.value && !limit.value) return text(`${s} 秒后可重发`, `Resend in ${s}s`)
  if (s > 60) {
    const minutes = Math.ceil(s / 60)
    return text(`${minutes} 分钟后重试`, `Retry in ${minutes} min`)
  }
  return text(`${s} 秒后重试`, `Retry in ${s}s`)
})
const warning = computed(() => {
  if (waiting.value) {
    switch (limit.value?.detail) {
      case 'mail_budget_exhausted':
        return text('今天的邮件发送额度已用完。', 'The daily email limit has been reached.')
      case 'mail_cooldown':
        return text('刚刚已申请过邮件，请稍候。', 'You just requested an email. Please wait.')
      case 'too_many_requests':
        return text('请求过于频繁，请稍后再试。', 'Too many requests. Please try again later.')
    }
  }
  if (error.value !== null) return message(text('请检查邮箱地址。', 'Check the email address.'))
  return ''
})
const until = ref(0)
watch(until, (end, _, cleanup) => {
  const timer = window.setInterval(() => {
    seconds.value = Math.max(0, Math.ceil((end - Date.now()) / 1000))
    if (!seconds.value) window.clearInterval(timer)
  }, 1000)
  cleanup(() => window.clearInterval(timer))
})
function waitForRetry(duration: number, address = '') {
  waitingFor.value = address.toLowerCase()
  seconds.value = duration
  until.value = Date.now() + duration * 1000
}
watch(email, () => {
  challenge.value = undefined
  solution.value = ''
  error.value = null
})

async function send() {
  if (busy.value || waiting.value) return
  await run(async () => {
    const address = {
      email: email.value.trim(),
      lang: en.value ? 'en' : 'zh',
      ...(challenge.value && {
        challenge_id: challenge.value.id,
        challenge_answer: solution.value,
      }),
    }
    if (props.recover) {
      await pressRequest('request-management', address)
    } else {
      const result = await pressRequest<{ request: string }>('subscribe', {
        ...address,
        ...(choice.value ? { plan: choice.value } : prefs.value),
        correction: correction.value,
      })
      correction.value = result.request
    }
    challenge.value = undefined
    solution.value = ''
    if (pilot) waitForRetry(60, address.email)
    resent.value = pending.value
    pending.value = true
    await nextTick()
    answer.value?.focus()
  })
  const rule = limit.value
  if (!rule) return
  error.value = null
  solution.value = ''
  if (rule.detail === 'challenge_required') {
    // Return to the original form with the submitted address and preferences intact.
    pending.value = false
    retryChallenge.value = !!challenge.value
    challenge.value = rule.challenge
    await nextTick()
    solutionInput.value?.focus()
  } else {
    challenge.value = undefined
    waitForRetry(rule.retry_after, rule.detail === 'mail_cooldown' ? email.value : '')
  }
}
async function edit() {
  pending.value = false
  error.value = null
  await nextTick()
  input.value?.focus()
  input.value?.select()
}
</script>

<template>
  <section v-if="pilot && !recover && !choice" class="catalog" ref="chooser" tabindex="-1">
    <div class="intro">
      <div>
        <h1 class="headline">{{ text('订阅全球早晚刊', 'Subscribe to HotDay') }}</h1>
        <p>
          {{
            text(
              '几分钟读完全球要闻，每篇都能回到原文。',
              'Global news in minutes, with sources for every story.',
            )
          }}
        </p>
      </div>
      <a
        v-if="latest.status === 'ready'"
        class="issue"
        :href="'#live/issue/' + latest.value.id"
        @click.prevent="emit('navigate', '/issue/' + latest.value.id)"
      >
        <IssueCover :key="latest.value.id" :issue="latest.value" />
        <span
          >{{ text('试读第 ', 'Read № ') }}{{ latest.value.number }}{{ text(' 期 →', ' →') }}</span
        >
      </a>
    </div>
    <SubscriptionPlans :prices="prices" :unavailable="unavailable" @choose="choose" @retry="load" />
    <div class="row spread foot">
      <p class="caption">
        {{
          text(
            'Demo 免费和 Pro 共用每邮箱一期的额度，不会每天发刊。',
            'Demo limit of one sample per email across all plans. No daily delivery.',
          )
        }}
      </p>
    </div>
  </section>
  <section v-else-if="pending" class="account" :aria-busy="busy">
    <h1 ref="answer" tabindex="-1" class="headline">
      {{ text('请查收邮件', 'Check your inbox') }}
    </h1>
    <p>
      <strong>{{ email }}</strong>
    </p>
    <p v-if="recover">
      {{
        text(
          '如果这个邮箱有可管理的订阅或会员，我们会发去专用的管理链接。',
          'If you have a subscription or membership, we’ll send a private management link.',
        )
      }}
    </p>
    <p v-else-if="paidPlan(choice)">
      {{ name(choice) }} ·
      {{
        text(
          '请在 24 小时内打开邮件链接，核对方案并前往 Stripe 测试付款。完成付款后即可进入会员中心。',
          'Open the link within 24 hours to review your plan and continue to Stripe test checkout. Your account opens after payment.',
        )
      }}
    </p>
    <p v-else-if="choice === 'sample'">
      {{
        text(
          '请在 24 小时内打开邮件链接，确认领取一期样刊。',
          'Open the email link within 24 hours to confirm your sample.',
        )
      }}
    </p>
    <p v-else>
      {{
        text(
          '请在 24 小时内打开最新的确认信，点击页面上的确认按钮。已有订阅会收到管理链接。',
          'Open the latest confirmation email within 24 hours and confirm on the page. Existing readers will receive a management link.',
        )
      }}
    </p>
    <p class="caption">
      {{ text('没看到邮件？请检查垃圾邮件文件夹。', 'Can’t find it? Check your spam folder.') }}
    </p>
    <p v-if="warning" class="accent" role="alert">{{ warning }}</p>
    <p v-else-if="resent && !busy" role="status" class="accent">
      {{ text('已重新申请，请查收最新邮件。', 'Requested again. Look for the newest email.') }}
    </p>
    <div class="row">
      <button class="primary" data-action="resend" :disabled="busy || waiting" @click="send">
        {{
          busy
            ? text('提交中…', 'Sending…')
            : waiting
              ? countdown
              : recover
                ? text('重发管理链接', 'Resend link')
                : text('重发确认信', 'Resend confirmation')
        }}
      </button>
      <button v-if="choice" data-action="back-to-plans" :disabled="busy" @click="choose()">
        {{ text('返回方案', 'Back to plans') }}
      </button>
      <button data-action="correct" :disabled="busy" @click="edit">
        {{ text('更正邮箱', 'Change email') }}
      </button>
    </div>
  </section>
  <div v-else class="signup" :class="{ recover: recover || pilot }">
    <section v-if="!recover && !pilot" class="sample">
      <p class="kicker">{{ text('最新一期', 'Latest issue') }}</p>
      <template v-if="latest.status === 'ready'">
        <div class="lead">
          <a
            :aria-label="text('阅读本期', 'Read issue')"
            :href="'#live/issue/' + latest.value.id"
            @click.prevent="emit('navigate', '/issue/' + latest.value.id)"
          >
            <IssueCover :key="latest.value.id" :issue="latest.value" />
          </a>
          <div>
            <p class="accent">{{ stamp(latest.value) }}</p>
            <h2 lang="zh-CN">{{ latest.value.title }}</h2>
            <p class="caption">{{ count(latest.value) }}</p>
          </div>
        </div>
        <p class="summary" lang="zh-CN">{{ latest.value.summary }}</p>
        <div class="row spread">
          <a
            class="accent"
            :href="'#live/issue/' + latest.value.id"
            @click.prevent="emit('navigate', '/issue/' + latest.value.id)"
            >{{ text('阅读本期 →', 'Read issue →') }}</a
          >
          <a
            class="caption"
            :href="latest.value.items[0].sources[0].url"
            target="_blank"
            rel="noopener noreferrer"
            >{{ latest.value.items[0].sources[0].name }} ↗</a
          >
        </div>
      </template>
      <p v-else-if="latest.status === 'loading'" role="status">
        {{ text('正在读取刊物…', 'Loading editions…') }}
      </p>
      <div v-else>
        <p role="status">
          {{
            latest.code === 404
              ? text('暂无已发布的刊物。', 'No issues yet.')
              : text('暂时无法加载刊物。', 'Could not load the editions.')
          }}
        </p>
        <button class="accent" @click="emit('retry')">{{ text('重试', 'Retry') }}</button>
      </div>
    </section>
    <form :aria-busy="busy" @submit.prevent="send">
      <div>
        <h1 class="headline">
          {{
            recover
              ? text('获取管理链接', 'Request a management link')
              : choice
                ? name(choice)
                : text('订阅全球早晚刊', 'Subscribe to HotDay')
          }}
        </h1>
        <p v-if="paidPlan(choice)" class="caption">
          {{
            text(
              '验证邮箱后，前往 Stripe 完成测试付款。请只用测试卡，不会实际扣款。',
              'Verify your email, then complete Stripe test checkout. Use only a test card. No real charges.',
            )
          }}
        </p>
        <p v-else-if="choice === 'sample'" class="caption">
          {{
            text(
              '确认邮箱后可领取一期正文和 PDF 下载链接。每个邮箱限领一次，不会自动续订。',
              'Confirm your email to receive one issue and a PDF link. One per address, with no renewal.',
            )
          }}
        </p>
        <p v-else class="caption">
          {{
            recover
              ? text(
                  '输入订阅时使用的邮箱，凭邮件中的链接管理订阅。',
                  'Enter the address you subscribed with. Use the link in your email to manage your subscription.',
                )
              : text(
                  '定稿后送到邮箱，可随时暂停或退订。',
                  'Get each edition in Chinese as soon as it’s ready. Pause or unsubscribe anytime.',
                )
          }}
        </p>
      </div>
      <fieldset class="fields" :disabled="busy">
        <label for="reader-email"
          >{{ text('邮箱地址', 'Email address') }}
          <input
            id="reader-email"
            ref="input"
            v-model.trim="email"
            type="email"
            name="email"
            required
            maxlength="254"
            autocomplete="email"
            autocapitalize="none"
            spellcheck="false"
          />
        </label>
        <ReaderPreferences v-if="!recover && !pilot" v-model="prefs" />
        <label v-if="challenge" for="mail-answer">
          {{
            retryChallenge
              ? text('验证未通过，请回答新问题', 'Try the new question to verify')
              : text('请完成验证', 'Please verify')
          }}
          <span dir="ltr">{{ challenge.question }}</span>
          <input
            id="mail-answer"
            ref="solutionInput"
            v-model.trim="solution"
            name="challenge_answer"
            type="text"
            inputmode="numeric"
            autocomplete="off"
            required
            maxlength="8"
          />
        </label>
        <p v-if="warning" class="accent" role="alert">{{ warning }}</p>
        <div class="row spread">
          <button
            class="primary"
            type="submit"
            :disabled="waiting"
            :data-action="recover ? 'request-management' : 'subscribe'"
          >
            {{
              busy
                ? text('提交中…', 'Sending…')
                : waiting
                  ? countdown
                  : recover
                    ? text('发送管理链接', 'Send link')
                    : text('发送确认信', 'Send confirmation')
            }}
            →
          </button>
          <button
            v-if="choice"
            type="button"
            data-action="change-plan"
            class="accent"
            @click="choose()"
          >
            {{ text('更换方案', 'Change plan') }}
          </button>
          <button
            v-else
            type="button"
            class="caption"
            @click="emit('navigate', recover ? '/subscribe' : '/manage')"
          >
            {{
              recover
                ? text('查看订阅方案', 'View plans')
                : text('已有订阅？管理订阅', 'Manage subscription')
            }}
          </button>
        </div>
      </fieldset>
    </form>
  </div>
</template>

<style scoped>
.intro {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  margin: clamp(36px, 4vw, 54px) 0 clamp(24px, 3vw, 36px);
}
.intro .headline {
  font-size: clamp(34px, 3.6vw, 52px);
}
.intro p {
  color: var(--muted);
  margin-top: 10px;
  font-size: 18px;
}
.issue {
  display: grid;
  grid-template-columns: 68px 1fr;
  align-items: center;
  gap: 22px;
  color: var(--accent);
  font-size: 15px;
}
.issue :deep(.issue-cover) {
  transform: rotate(-6deg);
}
.foot {
  margin-top: 20px;
}
.signup.recover {
  border-top: 2px solid var(--headline);
  margin-top: clamp(30px, 6vw, 80px);
  padding-top: 26px;
}
@media (max-width: 800px) {
  .intro {
    margin: 24px 0 20px;
    display: block;
  }
  .intro .headline {
    font-size: 29px;
  }
  .intro p {
    margin-top: 6px;
    font-size: 15px;
  }
  .issue {
    display: none;
  }
  .foot {
    margin-top: 14px;
  }
}

.signup {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.13fr);
  gap: clamp(24px, 4vw, 62px);
  padding-top: 16px;
}
.recover {
  display: block;
  max-width: 560px;
  margin: auto;
}
.sample {
  align-self: start;
  display: grid;
  gap: 24px;
}
.kicker {
  padding-bottom: 10px;
  border-bottom: 1px solid var(--rule);
  font: 700 20px/1.5 var(--serif);
}
.lead {
  display: grid;
  align-items: center;
  grid-template-columns: 32% minmax(0, 1fr);
  gap: 24px;
}
.lead h2 {
  margin-block: 12px;
  font: 700 24px/1.5 var(--serif);
  color: var(--headline);
}
.lead .accent {
  font-size: var(--text-meta);
}
form {
  display: grid;
  gap: 24px;
}
form .headline {
  font-size: clamp(26px, 2.3vw, 34px);
  margin-bottom: 6px;
}
label {
  font-weight: 600;
}
input {
  margin-top: 8px;
  font-weight: 400;
}
@media (min-width: 901px) {
  .sample + form {
    border-left: 1px solid var(--rule);
    padding-left: clamp(24px, 4vw, 62px);
  }
}
@media (max-width: 900px) {
  .signup {
    display: block;
    padding-top: 0;
  }
  .sample {
    gap: 12px;
    padding-bottom: 20px;
    margin-bottom: 22px;
    border-bottom: 1px solid var(--rule);
  }
  .lead {
    grid-template-columns: 24% minmax(0, 1fr);
    gap: 16px;
  }
  .lead h2 {
    font-size: 19px;
    margin-block: 6px;
  }
  .lead .accent,
  .lead .caption {
    font-size: 13px;
  }
  .kicker {
    display: none;
  }
  .summary {
    font-size: 15px;
  }
}
</style>
