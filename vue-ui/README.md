# vue-ui

Current frontend for **https://www.hotday.uk/**.

## Stack

- Vue 3
- Vite
- TypeScript
- Tailwind CSS
- Vue Router
- vue-i18n

## Requirements

- Node.js 22.x
- pnpm

## Install

```bash
pnpm install
```

## Development

```bash
pnpm run dev
```

## Build

```bash
pnpm run build
```

Build output will be generated in `dist/`.

## Preview build locally

```bash
pnpm run preview
```

## Lint

```bash
pnpm run lint
```

## HotDay reader on demo.hotday.uk

Run `node preview.mjs dev` to test the reader against the public HotDay API.
The reader uses live boards and stores preferences under `hotday-review-*` on
the demo origin. Feedback links open GitHub Issues. The two RSS feeds cover
rankings. The reader does not collect email addresses or submit messages.

`node preview.mjs` builds the reader into `dist-review/`. Keep this separate
from the live entry point in `src/App.vue` and its `dist/` output.

### Live first screen

Use `node preview.mjs snapshot` for demo.hotday.uk. The client build is in
`dist-review/`, the private Node renderer in `dist-renderer/`. The public homepage
and old layout URLs all show the same live rankings.

Install the versioned assets and licenses under `/var/www/demo.hotday.uk/`.
Place dist-renderer/index.html (with styles), dist-renderer/snapshot.mjs and deploy/demo/update.mjs in
`/opt/hotday-demo/`. The demo service writes the first six boards into
`feed/index.html` and all boards to `feed/ranks.json`. The web root index.html
is a symlink to feed/index.html. Run the service after each build before switching
the homepage. The timer refreshes the snapshot every five minutes. A failed run
leaves the last successful page in place. Publishing the raw HTML over the
symlink would bypass the first-screen snapshot.

### Archived edition

The reader keeps its categories and actions in one header. On narrow screens,
swipe the navigation horizontally or use the menu beside it. The route
`#live/mail` displays the HTML body and inline images from issue 013. The files
under `src/preview/public/sample/` are only for the demo. Install that directory
as `/var/www/demo.hotday.uk/sample/` alongside the built assets. Keep delivery
headers, recipient information, costs, internal notes and attachments private.
The original Chinese email retains its own typography and media queries inside
a sandboxed iframe. The web edition does not include the PDF attachment.
