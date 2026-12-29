import { nextTick } from 'vue'

export const pressPages = ['read', 'story', 'mail'] as const
export type PressPage = (typeof pressPages)[number]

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
