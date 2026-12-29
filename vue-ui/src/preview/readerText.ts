import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

export const feedbackUrl = 'https://github.com/datehoer/hot-rank-web/issues'

export function useReaderText() {
  const { locale } = useI18n()
  const en = computed(() => locale.value === 'en')
  const text = (zh: string, english: string) => (en.value ? english : zh)
  const countText = (count: number) =>
    text(`${count} 条`, `${count} ${count === 1 ? 'item' : 'items'}`)
  const updatedText = (time: string) => text(`${time} 更新`, `Updated ${time}`)
  return { text, en, countText, updatedText }
}
