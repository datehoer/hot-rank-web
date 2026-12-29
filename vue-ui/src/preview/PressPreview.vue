<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import type { PressPage } from './readerMotion'
import { useReaderText } from './readerText'

const { text, en } = useReaderText()
const props = defineProps<{ page: PressPage }>()
const emit = defineEmits<{
  close: []
  'mail-ready': []
  navigate: [target: PressPage]
}>()
// The original email owns its CSS. Measure its body rather than the viewport
// so the parent is the only vertical scroll container, even after a resize.
// Retain its previous height while Back restores an older scroll offset.
const mailHeight = ref<number>()
const mailStatus = ref<'loading' | 'ready' | 'error'>('loading')
let stopMeasuring: (() => void) | undefined
function observeMail(event: Event) {
  const frame = event.currentTarget as HTMLIFrameElement
  const doc = frame.contentDocument
  if (!doc?.body.querySelector('table')) {
    mailStatus.value = 'error'
    return
  }
  function measure() {
    if (frame.isConnected && doc?.body)
      mailHeight.value = Math.ceil(doc.body.getBoundingClientRect().height)
  }
  function onKey(event: KeyboardEvent) {
    if (event.key === 'Escape') back()
  }
  const observer = new ResizeObserver(measure)
  observer.observe(doc.body)
  doc.addEventListener('keydown', onKey)
  stopMeasuring = () => {
    observer.disconnect()
    doc.removeEventListener('keydown', onKey)
  }
  measure()
  mailStatus.value = 'ready'
  void nextTick(() => {
    if (frame.isConnected) emit('mail-ready')
  })
}
function resetMail() {
  stopMeasuring?.()
  stopMeasuring = undefined
  mailStatus.value = 'loading'
}
onBeforeUnmount(resetMail)

const cover = '/sample/013.jpg'
const root = ref<HTMLElement>()
const title = computed(() =>
  text(
    '探测器从弯月形的地球上看见海面闪光',
    'A spacecraft spots a glint of sunlight on Earth’s ocean',
  ),
)
const summary = computed(() =>
  text(
    '阿波菲斯探测器观测到，地球受光面收窄时部分近红外波段反射率持平甚至上升，研究认为海面闪光能解释部分变化。',
    'The Apophis spacecraft found that Earth’s reflectance in some near-infrared bands stayed level or rose as the illuminated crescent narrowed. Sunlight glinting off the ocean may explain part of the change.',
  ),
)
// These are the original sources linked in the archived edition.
const articleUrls = [
  'https://www.nature.com/articles/s41586-026-11381-y',
  'https://www.science.org/content/article/scientists-discover-entire-family-weird-particles-called-tetraquarks',
  'https://www.bbc.co.uk/news/articles/cm0eve81dlxro',
  'https://tecnoblog.net/noticias/china-vai-adotar-identidade-digital-individual-para-robos/',
  'https://www.bbc.co.uk/news/articles/crgj3p62pw05o',
]
const topics = computed(() =>
  en.value
    ? [
        ['02', 'How a map of the mouse brain traces a single neuron', 'Science'],
        ['03', 'Large Hadron Collider confirms three tetraquarks', 'Science'],
        ['07', 'How do customer service teams handle calls from AI?', 'Tech'],
        ['11', 'China’s new robot ID standard takes effect next February', 'Tech'],
        ['31', 'As hiking grows in Kenya, familiar trails still carry risks', 'World'],
      ]
    : [
        ['02', '小鼠全脑图谱怎样追到单个神经元', '科学现场'],
        ['03', '大型强子对撞机确认三种四夸克粒子', '科学现场'],
        ['07', '人工智能替人打电话，客服怎么接', '技术与人'],
        ['11', '中国机器人身份编码新标准明年二月实施', '技术与人'],
        ['31', '肯尼亚徒步升温，熟悉的山路也有风险', '各地现场'],
      ],
)
function go(target: PressPage) {
  emit('navigate', target)
}
function focusPage() {
  resetMail()
  void nextTick(() => root.value?.focus({ preventScroll: true }))
}
watch(() => props.page, focusPage)
onMounted(focusPage)
function back() {
  emit('close')
}
</script>

<template>
  <main
    ref="root"
    tabindex="-1"
    class="press-view"
    :data-page="page"
    :lang="en ? 'en' : 'zh-CN'"
    @keydown.esc.stop="back"
  >
    <section v-if="page === 'read'" class="read">
      <div class="between">
        <h2 class="read-title">
          <button :aria-label="text('返回上一页', 'Go back')" @click="back">
            <img width="21" height="21" src="./press/imgArrowLeft.svg" alt="" /></button
          >{{ text('全球早晚刊', 'Daily editions') }}
        </h2>
        <span class="muted caption">{{ text('往期选读', 'From the archive') }}</span>
      </div>
      <div class="feature">
        <button
          class="issue"
          :aria-label="text('阅读封面故事', 'Read cover story')"
          @click="go('story')"
        >
          <img :src="cover" width="566" height="800" alt="" fetchpriority="high" />
        </button>
        <div class="intro">
          <p class="red meta">
            {{ text('晚刊第 013 期　·　2026 年 12 月 20 日', 'Evening 013　·　20 Dec 2026') }}
          </p>
          <h1>{{ title }}</h1>
          <p class="summary">{{ summary }}</p>
          <button class="red" @click="go('story')">
            {{ text('阅读封面故事　→', 'Read the cover story →') }}
          </button>
        </div>
      </div>
      <div class="issue-actions">
        <p class="muted info">
          {{ text('本期共 32 篇简报', '32 briefs in this issue') }}
        </p>
        <button class="primary" @click="go('mail')">
          {{ text('阅读本期', 'Full issue in Chinese') }}
          <img width="16" height="16" src="./press/imgArrowRight.svg" alt="" />
        </button>
      </div>
      <h3>{{ text('本期选读', 'In this issue') }}</h3>
      <ol>
        <li v-for="([rank, headline, section], index) in topics" :key="rank">
          <span class="red number">{{ rank }}</span
          ><a :href="articleUrls[index]" target="_blank" rel="noopener noreferrer">{{ headline }}</a
          ><small>{{ section }}</small>
        </li>
      </ol>
    </section>
    <article v-else-if="page === 'story'" class="story">
      <div class="between">
        <button class="muted" @click="back">
          {{ text('←  返回本期', '← Back to this issue') }}</button
        ><span class="red caption">{{
          text('晚刊 013　/　科学现场', 'Evening 013 / Science')
        }}</span>
      </div>
      <h1>{{ title }}</h1>
      <p class="lead muted">{{ summary }}</p>
      <hr />
      <p>
        {{
          text(
            '当地球只露出一弯亮面，探测器却看到了更醒目的反光。阳光照到海面，再从水面反射出去，就像太阳落山时，海上拖出一条亮线。',
            'When only a crescent of Earth was lit, a spacecraft picked up a bright reflection. Sunlight bounced off the ocean, much like the bright path you see across the water at sunset.',
          )
        }}
      </p>
      <p>
        {{
          text(
            '如果在遥远的行星上也看到这种闪光，能不能判断那里有海？研究者先把地球当成一颗远方的行星，观察它在不同角度下留下的光谱。',
            'Could a similar glint reveal an ocean on a distant planet? Researchers treated Earth as a distant world and studied the spectrum of its reflected light from different angles.',
          )
        }}
      </p>
      <p>
        {{
          text(
            '云滴和液面留下的线索不同。拟建的宜居世界天文台计划在较小的角度寻找彩虹特征，再换一个角度捕捉液面的闪光。',
            'Cloud droplets and liquid surfaces reflect light differently. The proposed Habitable Worlds Observatory would look for the signature of a rainbow at smaller angles, then switch angles to catch glints from a liquid surface.',
          )
        }}
      </p>
      <p class="muted caption">
        <a
          href="https://www.nature.com/articles/s41586-026-11395-6"
          target="_blank"
          rel="noopener noreferrer"
          >{{
            text(
              '来源　Nature 研究论文　·　2026.12.16',
              'Source · Nature research paper · 16 Dec 2026',
            )
          }}
          ↗</a
        >
      </p>
      <hr />
      <div class="between">
        <strong>{{ text('本期还有 31 篇', '31 more stories') }}</strong>
        <button class="primary" @click="go('mail')">
          {{ text('阅读本期', 'Full issue')
          }}<img width="16" height="16" src="./press/imgArrowRight.svg" alt="" />
        </button>
      </div>
    </article>
    <div v-else-if="page === 'mail'" class="mail newsletter" key="mail">
      <header>
        <button @click="back">{{ text('←　返回', '← Back') }}</button>
        <span>{{ text('全球晚刊 · 第 013 期', 'Issue 013 · Original email in Chinese') }}</span>
      </header>
      <div class="original">
        <p v-if="mailStatus === 'loading'" class="tool-loading" role="status">
          {{ text('正在读取本期邮件…', 'Loading the email…') }}
        </p>
        <p v-if="mailStatus === 'error'" class="mail-error" role="alert">
          {{ text('邮件暂时无法显示。', 'The email could not be displayed.') }}
          <a href="/sample/013.html" target="_blank" rel="noopener noreferrer">{{
            text('打开原文', 'Open original')
          }}</a>
        </p>
        <iframe
          v-else
          src="/sample/013.html"
          :title="text('HotDay 全球晚刊第 013 期邮件', 'HotDay evening edition 013 in Chinese')"
          lang="zh-CN"
          :data-ready="mailStatus === 'ready'"
          :style="mailHeight ? { height: mailHeight + 'px' } : undefined"
          referrerpolicy="no-referrer"
          sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox"
          @load="observeMail"
        ></iframe>
      </div>
      <section>
        <button class="red" @click="go('story')">
          {{ text('阅读封面故事　→', 'Read the cover story →') }}
        </button>
        <small>{{
          text(
            '网页版仅收录邮件正文，不含 PDF 附件。',
            'This web edition includes the original email text without its PDF attachment.',
          )
        }}</small>
      </section>
    </div>
  </main>
</template>
<style scoped>
.press-view {
  --title-color: var(--navy, #11243e);

  outline: none;
  font: 400 var(--text-body) / 26px var(--sans);
  color: var(--ink);
  text-align: left;
  padding-bottom: 50px;
}
:global(.dark .press-view) {
  --title-color: var(--ink);
}
.press-view :is(article, section) {
  min-width: 0;
}
.press-view button {
  text-align: left;
  cursor: pointer;
}
.press-view a:hover,
.press-view button:hover {
  text-decoration: underline;
  text-underline-offset: 4px;
}
.press-view h1 {
  font: 900 31px/46px var(--serif);
}
.press-view h2 {
  font: 700 20px/32px var(--serif);
}
.press-view h3 {
  font: 700 26px/40px var(--serif);
}
.press-view hr {
  width: 100%;
  margin: 0;
  border: 0;
  border-top: 1px solid var(--rule);
}
.press-view small {
  font-size: 13px;
  line-height: 20px;
  color: var(--muted);
}
.red {
  color: var(--accent);
}
.number {
  font:
    400 17px/24px 'Source Serif 4',
    serif;
}
.muted {
  color: var(--muted);
}
.caption {
  font-size: var(--text-meta);
  line-height: 22px;
}
.info {
  font-size: var(--text-body);
  line-height: 26px;
}
.between,
.primary {
  display: flex;
  align-items: center;
}
.between {
  justify-content: space-between;
  gap: 8px;
}
.primary {
  padding: 0 18px;
  height: 44px;
  gap: 10px;
  background: #11243e;
  color: white;
  border-radius: 5px;
  white-space: nowrap;
}
.read,
.intro,
.story {
  display: flex;
  flex-direction: column;
  align-items: stretch;
}
.read-title {
  display: flex;
  align-items: center;
  gap: 12px;
}
.read-title button {
  min-height: 32px;
}
.read {
  max-width: 1000px;
  padding-top: 40px;
  gap: 28px;
  margin: auto;
}
.feature {
  display: grid;
  grid-template-columns: 28% minmax(0, 1fr);
  gap: clamp(36px, 5vw, 72px);
  align-items: center;
}
.issue img {
  display: block;
  width: 100%;
  height: auto;
}
.intro {
  gap: 22px;
}
.intro button {
  align-self: flex-start;
  min-height: 44px;
}
.meta {
  font-size: var(--text-meta);
  line-height: 22px;
}
.intro h1,
.story h1 {
  color: var(--title-color);
  font: 700 clamp(32px, 3vw, 42px) / 1.38 var(--serif);
  text-wrap: balance;
}
.summary {
  color: var(--muted);
  font-size: 18px;
  line-height: 1.75;
}
.issue-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px 24px;
  justify-content: space-between;
  border-block: 1px solid var(--rule);
  padding-block: 18px;
}
.read ol {
  display: grid;
  gap: 18px;
}
.read li {
  display: grid;
  grid-template-columns: 30px 1fr 76px;
  align-items: baseline;
  gap: 20px;
  font-size: 18px;
  line-height: 1.6;
}
.read li small {
  text-align: right;
}
.story {
  max-width: 800px;
  margin: auto;
  padding-top: 44px;
  gap: 24px;
}
.story > p:not(.caption, .lead) {
  font-size: 19px;
  line-height: 30px;
}
.story .lead {
  font: 500 20px/30px var(--serif);
}
/* Put standalone emails in the document scroll context so Back restores the
   reading position and the underlying navigation is not in the tab order. */
:global(.edition:has(> .press-view .mail)) {
  width: 100%;
}
:global(.edition:has(> .press-view .mail) > .edition-top) {
  display: none;
}
.press-view:has(.mail) {
  padding-bottom: 0;
}
.newsletter header,
.newsletter section {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0 22px;
  padding: 6px 3%;
  font-size: var(--text-meta);
}
.newsletter header {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--paper);
  border-bottom: 1px solid var(--rule);
}
.newsletter header span {
  color: var(--muted);
  font-size: 13px;
}
.newsletter button {
  min-height: 44px;
}
.newsletter section {
  padding-block: 14px 22px;
}
.newsletter small {
  width: 100%;
  margin-top: 4px;
}
.original {
  position: relative;
  min-height: 60dvh;
  color-scheme: light;
  background: #fffefa;
  color: #11243e;
}
.original .tool-loading {
  position: absolute;
  inset: 0;
  pointer-events: none;
  color: #625f59;
}
.original iframe {
  display: block;
  border: 0;
  width: 100%;
  height: 80dvh;
}
.original iframe[data-ready='false'] {
  visibility: hidden;
}
.mail-error {
  text-align: center;
  padding-block: 48px;
}
.mail-error a {
  text-decoration: underline;
}
.story > .between:first-child {
  min-height: 32px;
}
.story > .between:last-child {
  min-height: 48px;
}
.story .between strong {
  font-size: var(--text-body);
  font-weight: 500;
}
:global(.dark .read-title button img) {
  filter: brightness(2);
}
@media (max-width: 900px) {
  .read,
  .story {
    max-width: 620px;
    padding-top: 24px;
  }
  .read {
    gap: 22px;
  }
  .feature {
    gap: 20px;
  }
  .intro {
    gap: 12px;
  }
  .intro .summary {
    font-size: var(--text-body);
    line-height: 1.65;
  }
  .intro h1,
  .story h1 {
    font-size: 26px;
    line-height: 1.42;
  }
  .issue-actions {
    gap: 10px;
    padding-block: 16px;
  }
  .issue-actions .info {
    font-size: 15px;
    line-height: 24px;
  }
  .read h3 {
    font-size: 23px;
    line-height: 34px;
  }
  .read ol {
    gap: 24px;
  }
  .read li {
    grid-template-columns: 24px 1fr auto;
    gap: 10px;
    font-size: 15px;
    line-height: 24px;
  }
  .story {
    gap: 16px;
    padding-top: 22px;
  }
  .story .lead {
    font-size: var(--text-body);
    line-height: 25px;
  }
  .story > p:not(.caption, .lead) {
    font-size: var(--text-body);
    line-height: 26px;
  }
}
.press-view:lang(en) .between {
  flex-wrap: wrap;
}
.press-view:lang(en) .intro h1,
.press-view:lang(en) .story h1 {
  line-height: 1.25;
}
@media (max-width: 600px) {
  .feature {
    grid-template-columns: minmax(0, 1fr) 26%;
    gap: 14px 18px;
    align-items: center;
  }
  .intro {
    display: contents;
  }
  .issue {
    grid-column: 2;
    grid-row: 1 / span 2;
    align-self: center;
  }
  .meta {
    grid-column: 1;
    align-self: end;
    font-size: 12px;
    line-height: 20px;
  }
  .intro h1 {
    grid-column: 1;
    align-self: start;
    font-size: clamp(21px, 5.9vw, 26px);
  }
  .intro .summary,
  .intro button {
    grid-column: 1 / -1;
  }
  .intro button {
    justify-self: start;
    margin-block: -8px;
  }
  .newsletter header,
  .newsletter section {
    padding-inline: 16px;
  }
  .newsletter header {
    gap: 8px;
  }
  .newsletter header span {
    font-size: 12px;
  }
}
@media (max-width: 420px) {
  .press-view:lang(en) .primary {
    padding-inline: 12px;
  }
  .press-view:lang(en) .read > .between {
    gap: 4px;
  }
  .press-view:lang(en) .read-title {
    gap: 6px;
    font-size: 18px;
  }
  .press-view:lang(en) .read > .between .caption {
    font-size: 13px;
  }
}
@media (max-width: 360px) {
  .primary {
    padding-inline: 12px;
  }
}
</style>
