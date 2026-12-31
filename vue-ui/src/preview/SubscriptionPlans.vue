<script setup lang="ts">
import { computed } from 'vue'
import { ChevronRightIcon } from '@heroicons/vue/24/outline'
import { useReaderText } from './readerText'
import { dollars, type Offer, type Prices } from './checkout'

const props = defineProps<{ prices?: Prices; unavailable?: boolean; hideSample?: boolean }>()
const emit = defineEmits<{ choose: [offer: Offer]; retry: [] }>()
const { text } = useReaderText()
const periods = ['month', 'year'] as const
const saving = computed(() =>
  props.prices ? Math.round((1 - props.prices.year / (12 * props.prices.month)) * 100) : 0,
)
</script>

<template>
  <div class="offers">
    <p class="caption">
      {{
        text(
          'Demo 每个邮箱只寄一期样刊，升级后不重发。',
          'One sample per email across all plans. No daily delivery in this demo.',
        )
      }}
    </p>
    <section>
      <h3>HotDay Pro</h3>
      <p class="caption">
        {{
          text(
            '可选早刊、晚刊和 PDF 附件，可随时关闭自动续费。',
            'Choose an edition and receive a PDF attachment. Cancel renewal anytime.',
          )
        }}
      </p>
      <div v-if="prices" class="periods">
        <button
          v-for="period in periods"
          :key="period"
          :data-action="'choose-' + period"
          @click="emit('choose', period)"
        >
          <span class="option-name">
            {{ period === 'month' ? text('月付', 'Monthly') : text('年付', 'Annual') }}
            <small v-if="period === 'year' && saving > 0"
              >{{ text('省 ', 'Save ') }}{{ saving }}%</small
            >
          </span>
          <span class="price"
            ><b>{{ dollars(prices[period]) }}</b>
            {{ period === 'month' ? text('/ 月', '/ mo') : text('/ 年', '/ yr') }}
          </span>
          <ChevronRightIcon aria-hidden="true" />
        </button>
      </div>
      <p v-else-if="unavailable" role="alert">
        {{ text('暂时无法加载价格。', 'Prices are unavailable.') }}
        <button class="accent" @click="emit('retry')">{{ text('重试', 'Retry') }}</button>
      </p>
      <p v-else role="status">{{ text('正在读取价格…', 'Loading prices…') }}</p>
      <p class="caption">
        {{
          text(
            'Stripe 测试付款和续费，不会实际扣款。',
            'Stripe test checkout and renewal. No real charges.',
          )
        }}
      </p>
    </section>
    <button
      v-if="!hideSample"
      class="free"
      data-action="choose-sample"
      @click="emit('choose', 'sample')"
    >
      <span class="option-name">
        <strong>{{ text('免费样刊', 'Free sample') }}</strong>
        <span class="caption">{{
          text(
            '含正文和 PDF 下载链接，无需绑卡。',
            'One issue by email with a PDF link. No card required.',
          )
        }}</span>
      </span>
      <ChevronRightIcon aria-hidden="true" />
    </button>
  </div>
</template>

<style scoped>
.offers {
  display: grid;
  gap: 20px;
  grid-template-columns: minmax(0, 1fr);
}
.offers h3,
.free strong {
  display: block;
  font: 700 20px/30px var(--serif);
  margin-bottom: 4px;
  color: var(--ink);
}
.caption {
  line-height: 22px;
  display: block;
}
.periods {
  margin: 14px 0 10px;
  display: grid;
  gap: 10px;
}
.periods button,
.free {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  text-align: left;
}
.periods button {
  background: var(--wash);
  border-radius: 6px;
  padding: 10px 16px;
  min-height: 54px;
}
.option-name {
  flex: 1;
  font-weight: 500;
}
small {
  margin-inline-start: 6px;
  font-size: 13px;
  color: var(--accent);
  white-space: nowrap;
}
.price {
  flex: none;
  font-size: var(--text-meta);
  color: var(--muted);
}
.price b {
  font: 700 20px/1.25 var(--serif);
  color: var(--ink);
}
svg {
  flex: none;
  width: 17px;
  color: var(--muted);
}
.free {
  border-top: 1px solid var(--rule);
  padding: 18px 16px 0 0;
}
.free .caption {
  font-weight: 400;
}
.offers button:hover {
  text-decoration: none;
}
.periods button:hover {
  filter: brightness(0.95);
}
button:hover svg,
button:hover .option-name,
.free:hover strong {
  color: var(--accent);
}
@media (max-width: 450px) {
  .periods button {
    padding-inline: 12px;
    gap: 8px;
  }
  .free {
    padding-right: 12px;
  }
}
@media (max-width: 360px) {
  small {
    display: block;
    margin: 0;
    line-height: 18px;
  }
}
</style>
