<script setup lang="ts">
import { computed } from 'vue'
import { useReaderText } from './readerText'
import { dollars, type Offer, type Prices } from './checkout'

const props = defineProps<{ prices?: Prices; unavailable?: boolean; hideSample?: boolean }>()
const emit = defineEmits<{ choose: [offer: Offer]; retry: [] }>()
const { text } = useReaderText()
const saving = computed(() =>
  props.prices ? Math.round((1 - props.prices.year / (12 * props.prices.month)) * 100) : 0,
)
</script>

<template>
  <div class="offers" :class="{ single: hideSample }">
    <section class="pro">
      <h2>HotDay Pro</h2>
      <p>
        {{
          text(
            '自选早刊或晚刊，可附完整 PDF。随时取消续订。',
            'Choose editions, email format and PDF attachments. Cancel renewal anytime in your account.',
          )
        }}
      </p>
      <div v-if="prices" class="options">
        <button data-action="choose-month" @click="emit('choose', 'month')">
          <span>{{ text('月付', 'Monthly') }}</span>
          <span
            ><b>{{ dollars(prices.month) }}</b> {{ text('/ 月', '/ mo') }}</span
          >
          <span aria-hidden="true">→</span>
        </button>
        <button data-action="choose-year" @click="emit('choose', 'year')">
          <span
            >{{ text('年付', 'Annual') }}
            <em v-if="saving > 0">{{ text('省 ', 'Save ') }}{{ saving }}%</em></span
          >
          <span
            ><b>{{ dollars(prices.year) }}</b> {{ text('/ 年', '/ yr') }}</span
          >
          <span aria-hidden="true">→</span>
        </button>
      </div>
      <p v-else-if="unavailable" role="alert">
        {{ text('暂时无法加载价格。', 'Prices are unavailable.') }}
        <button class="accent" @click="emit('retry')">{{ text('重试', 'Retry') }}</button>
      </p>
      <p v-else role="status">{{ text('正在读取价格…', 'Loading prices…') }}</p>
      <small class="caption">{{
        text(
          'Stripe 模拟付款和续订，不会实际扣款。',
          'Stripe test checkout and simulated renewals. No real charges.',
        )
      }}</small>
    </section>
    <section v-if="!hideSample" class="free">
      <h2>{{ text('免费样刊', 'Free sample') }}</h2>
      <p>
        {{
          text(
            '先读一期再决定。确认邮箱后，收取本期正文和 PDF 下载链接。',
            'Try one issue by email with the full text and a PDF download link.',
          )
        }}
      </p>
      <button data-action="choose-sample" @click="emit('choose', 'sample')">
        {{ text('免费领取一期', 'Get one free issue') }} <span aria-hidden="true">→</span>
      </button>
      <small class="caption">{{
        text('无需绑卡，不会自动开通会员。', 'No card or automatic subscription.')
      }}</small>
    </section>
  </div>
</template>

<style scoped>
.offers {
  border-top: 2px solid var(--headline);
  border-bottom: 1px solid var(--rule);
  display: grid;
  grid-template-columns: 1.23fr 1fr;
  padding-block: clamp(26px, 3vw, 38px);
}
.offers.single {
  grid-template-columns: minmax(0, 1fr);
}
.offers section {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.offers:not(.single) .pro {
  padding-right: clamp(32px, 4vw, 64px);
}
.free {
  padding-left: clamp(32px, 4vw, 64px);
  border-left: 1px solid var(--rule);
}
h2 {
  font: 700 28px/1.25 var(--serif);
  color: var(--headline);
}
.pro h2 {
  font:
    400 30px/1.17 'DM Serif Display',
    var(--serif);
}
.options {
  display: grid;
  gap: 10px;
  margin-top: 7px;
}
.options button,
.free button {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  min-height: 56px;
  text-align: left;
  padding: 10px 18px;
  font-size: 16px;
  font-weight: 500;
  border-radius: 4px;
  line-height: 1.4;
  color: var(--headline);
  border: 1px solid var(--headline);
}
.options button {
  background: var(--headline);
  color: var(--paper);
}
.options button span:first-child {
  flex: 1;
}
.options button span:nth-child(2) {
  font-size: 14px;
}
.options b {
  font: bold 23px/1.15 var(--serif);
}
.options em {
  font-size: 13px;
  margin-inline-start: 6px;
  font-style: normal;
}
button [aria-hidden] {
  font-size: 21px;
}
.free button {
  margin-top: auto;
}
.options button:hover,
.free button:hover {
  text-decoration: none;
  color: var(--paper);
  background: var(--accent);
  border-color: var(--accent);
}
small {
  display: block;
}
@media (max-width: 800px) {
  .offers {
    grid-template-columns: minmax(0, 1fr);
    padding-block: 20px;
  }
  .offers:not(.single) .pro {
    padding-right: 0;
  }
  .free {
    border: none;
    padding: 19px 0 0;
    margin-top: 18px;
    border-top: 1px solid var(--rule);
  }
  .offers section {
    gap: 9px;
  }
  .offers h2 {
    font-size: 23px;
  }
  .options {
    margin-top: 4px;
    gap: 8px;
  }
  .options button,
  .free button {
    min-height: 48px;
    padding: 8px 12px;
    gap: 8px;
  }
  .options b {
    font-size: 21px;
  }
  .options em {
    margin-inline-start: 2px;
  }
}
@media (max-width: 360px) {
  .options em {
    display: block;
    margin: 0;
  }
}
</style>
