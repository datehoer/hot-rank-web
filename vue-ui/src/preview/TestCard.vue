<script setup lang="ts">
import { useReaderText } from './readerText'
defineProps<{ claimed?: boolean }>()
const { text } = useReaderText()
</script>

<template>
  <p v-if="claimed" class="caption" data-sample-claimed>
    {{
      text('你已领过样刊，开通 Pro 不会重复寄送。', 'You’ve already received your one demo issue.')
    }}
  </p>
  <details class="caption">
    <summary>{{ text('查看测试卡信息', 'Show test card details') }}</summary>
    <p>{{ text('卡号', 'Card') }} <strong dir="ltr">4242 4242 4242 4242</strong></p>
    <p>
      {{
        text(
          '填写未来的有效期、任意三位安全码和虚构的账单资料。请勿使用真实银行卡。',
          'Use a future expiry date, any three-digit CVC and fictional billing details. Do not use a real card.',
        )
      }}
    </p>
  </details>
</template>

<style scoped>
summary {
  cursor: pointer;
  color: var(--accent);
  padding-block: 6px;
}
strong {
  user-select: all;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
p {
  margin-block: 6px;
}
</style>
