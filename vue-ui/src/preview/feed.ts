import type { HotSection } from '@/api/hotRank'
import { getHotRank, getTodayTopNews } from '@/api/hotRank'
import { renderSafeMarkdown, safeExternalUrl } from '@/utils/safeAgentContent'

export const categories = ['全部', '关注', '资讯', '科技', '社区', '娱乐', '财经']
const groups = [
  ['财经', /加密货币|华尔街|彭博|金融时报|电商报|第一财经|金十|雪球|Bizwatch|白鲸出海/i],
  [
    '科技',
    /掘金|少数派|36氪|破解|安全|CSDN|GitHub|虎嗅|IT之家|看雪|MCP|产品经理|优设|News Yc|Hacker News|爱范儿|酷安|heise|Geekzone|要知/i,
  ],
  [
    '社区',
    /贴吧|微博|知乎|虎扑|v2ex|nodeseek|linuxdo|Mumsnet|5Channel|宽带山|水木|站酷|mydealz|DC Inside|Nate Pann|OzBargain|Cheapies|汽车之家|易车|懂车帝/i,
  ],
  ['娱乐', /B站|抖音|AcFun|3DM|开眼|起点|TapTap|纵横|Steam|机核|微信阅读/i],
] as const

export function category(name: string) {
  return groups.find(([, pattern]) => pattern.test(name))?.[0] ?? '资讯'
}

export async function loadBoards(useSnapshot = false) {
  if (useSnapshot) {
    try {
      const response = await fetch('/feed/ranks.json', {
        cache: 'no-cache',
        signal: AbortSignal.timeout(8000),
      })
      if (response.ok) {
        const snapshot = await response.json()
        if (Date.now() - snapshot.fetchedAt < 15 * 60 * 1000)
          return normalizeBoards(snapshot.boards)
      }
    } catch {
      // Keep the rendered boards visible while retrying the public API.
    }
  }
  const response = await getHotRank()
  if (response.code !== 200 || !Array.isArray(response.data)) throw new Error('榜单暂不可用')
  return normalizeBoards(response.data)
}
export function normalizeBoards(input: HotSection[]) {
  const boards = input.filter(
    (section) =>
      typeof section?.name === 'string' &&
      section.name.trim() &&
      Array.isArray(section.data) &&
      section.data.length,
  )
  if (!boards.length) throw new Error('暂无榜单')
  return boards.map((section) => ({
    name: section.name,
    insert_time: typeof section.insert_time === 'string' ? section.insert_time : undefined,
    data: section.data.map((item) => ({
      hot_label: item.hot_label,
      hot_value: item.hot_value,
      hot_url:
        section.name === 'News Yc' && /^item\?id=\d+$/.test(item.hot_url)
          ? 'https://news.ycombinator.com/' + item.hot_url
          : (safeExternalUrl(item.hot_url) ?? ''),
    })),
  }))
}

function decode(value: string) {
  if (!value) return ''
  return value.replace(/\\u([0-9a-f]{4})/gi, (_, hex) => String.fromCharCode(parseInt(hex, 16)))
}

export async function loadNews() {
  const result = await getTodayTopNews()
  if (result.code === 202) return null
  if (result.code !== 200 || !Array.isArray(result.data)) throw new Error('要闻暂不可用')
  return result.data.map((item) => ({
    ...item,
    hot_url: safeExternalUrl(decode(item.hot_url)) ?? '',
    hot_label: decode(item.hot_label),
    hot_tag: decode(item.hot_tag),
    hot_source: decode((item as { hot_source?: string }).hot_source ?? ''),
    hot_content: decode(item.hot_content),
    content: renderSafeMarkdown(decode(item.content)),
  }))
}
