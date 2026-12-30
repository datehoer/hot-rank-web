import { nextTick } from 'vue'

import { newsletterEnabled, publicationPages, subscriptionPages } from './newsletter'

const archivedPages = ['read', 'story', 'mail'] as const
export type PressPage = (typeof archivedPages)[number]
export function resolvePressPage(page: string) {
  // Bookmarks to the original story and email always refer to the same public sample.
  if (newsletterEnabled) {
    const publication = publicationPages.find((name) => page === name)
    if (publication) return { view: 'publication', page: publication } as const
    const subscription = subscriptionPages.find((name) => page === name)
    if (subscription) return { view: 'subscription', page: subscription } as const
  }
  const sample = archivedPages.find((name) => page === name)
  return sample ? ({ view: 'sample', page: sample } as const) : null
}

let active: ViewTransition | undefined
let sequence = 0
// Capture the current reading position before changing the DOM. The header and
// cover have their own transitions so they stay in place while the text moves.
export function switchPage(change: () => void, scrollY = 0, returning = false) {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
  // A skipped transition still runs its callback. A second navigation must win.
  const requested = ++sequence
  const update = async () => {
    if (requested !== sequence) return
    change()
    await nextTick()
    if (requested !== sequence) return
    window.scrollTo({ top: scrollY, behavior: 'instant' })
    if (!reduced && !document.startViewTransition) {
      document
        .querySelector(
          '.press-view, .board-detail, .reader-news, .edition > main:not([style*="display: none"])',
        )
        ?.animate([{ opacity: 0.6 }, { opacity: 1 }], {
          duration: returning ? 120 : 160,
          easing: 'ease-out',
        })
    }
  }
  active?.skipTransition()
  if (reduced || !document.startViewTransition) {
    void update()
    return
  }
  const transition = document.startViewTransition(update)
  active = transition
  // Skipping an overlapping navigation rejects ready, but the DOM update still runs.
  void transition.ready.catch(() => {})
  void transition.finished.finally(() => {
    if (active !== transition) return
    active = undefined
  })
}
