import DOMPurify from 'dompurify'
import MarkdownIt from 'markdown-it'

const SAFE_HTTP_URL = /^https?:\/\//i

export const safeExternalUrl = (value?: string | null): string | null => {
  if (typeof value !== 'string' || !SAFE_HTTP_URL.test(value.trim())) return null

  try {
    const url = new URL(value.trim())
    if (!['http:', 'https:'].includes(url.protocol)) return null
    if (url.username || url.password) return null
    return url.href
  } catch {
    return null
  }
}

const markdown = new MarkdownIt({
  html: false,
  breaks: true,
  linkify: false,
})

markdown.disable(['link', 'autolink'])

export const renderSafeMarkdown = (answer: string): string =>
  DOMPurify.sanitize(markdown.render(answer), {
    ALLOWED_TAGS: [
      'blockquote',
      'br',
      'code',
      'del',
      'em',
      'h1',
      'h2',
      'h3',
      'hr',
      'li',
      'ol',
      'p',
      'pre',
      'strong',
      'table',
      'tbody',
      'td',
      'th',
      'thead',
      'tr',
      'ul',
    ],
    ALLOWED_ATTR: [],
    ALLOW_DATA_ATTR: false,
  })

export interface Citation {
  source_id: string
  number: number
  title: string
  platform: string
  url: string
}

export function parseCitation(value: unknown): Citation | null {
  if (!value || typeof value !== 'object') return null
  const raw = value as Partial<Citation>
  const url = safeExternalUrl(raw.url)
  if (
    !url ||
    typeof raw.source_id !== 'string' ||
    !raw.source_id ||
    typeof raw.number !== 'number' ||
    !Number.isSafeInteger(raw.number) ||
    raw.number < 1
  ) {
    return null
  }
  return {
    source_id: raw.source_id,
    number: raw.number,
    title: typeof raw.title === 'string' ? raw.title : '',
    platform: typeof raw.platform === 'string' ? raw.platform : '',
    url,
  }
}

// Markdown links and HTML stay disabled. Only numbered references with a
// matching citation event in this turn can acquire a destination.
export function renderCitedAnswer(answer: string, citations: readonly Citation[]): string {
  const html = renderSafeMarkdown(answer)
  if (!citations.length) return html
  const sources = new Map(citations.map((citation) => [citation.number, citation]))
  const template = document.createElement('template')
  template.innerHTML = html
  const walker = document.createTreeWalker(template.content, NodeFilter.SHOW_TEXT)
  const nodes: Text[] = []
  while (walker.nextNode()) {
    const node = walker.currentNode as Text
    if (!node.parentElement?.closest('pre,code') && node.data.includes('[')) nodes.push(node)
  }
  for (const node of nodes) {
    const parts = document.createDocumentFragment()
    let start = 0
    for (const match of node.data.matchAll(/\[([1-9]\d*)\](?!\()/g)) {
      const source = sources.get(Number(match[1]))
      const href = safeExternalUrl(source?.url)
      if (!source || !href) continue
      const link = document.createElement('a')
      link.href = href
      link.target = '_blank'
      link.rel = 'noopener noreferrer nofollow'
      link.textContent = match[0]
      link.title = source.title
      link.setAttribute('aria-label', `${match[0]} ${source.title || source.url}`)
      parts.append(node.data.slice(start, match.index), link)
      start = match.index + match[0].length
    }
    if (start) {
      parts.append(node.data.slice(start))
      node.replaceWith(parts)
    }
  }
  return template.innerHTML
}
