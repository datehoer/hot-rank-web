'use strict';

// Runs inside an offline Chromium page. Measure the real print fonts and images.
module.exports = async function compose(issue) {
  const root = document.querySelector('main');
  const compact = issue.typography === 'compact';
  if (compact) root.classList.add('compact');
  function add(parent, tag, cls = '', text = '') {
    const el = document.createElement(tag);
    el.className = cls;
    el.textContent = text;
    parent?.append(el);
    return el;
  }
  function link(parent, target, text, cls) {
    const anchor = add(parent, 'a', cls, text);
    anchor.href = target;
    return anchor;
  }
  function sheet(cls, id) {
    const p = add(root, 'section', cls);
    p.id = id;
    return p;
  }
  const pad = n => String(n).padStart(2, '0');
  const box = el => el.getBoundingClientRect();
  const {number, articles} = issue;
  const am = issue.slot === 'morning';
  const edition = am ? '全球早刊' : '全球晚刊';
  const english = am ? 'Morning edition' : 'Evening edition';
  const date = new Date(issue.date + 'T12:00:00Z');
  const day = '星期' + '日一二三四五六'[date.getUTCDay()];
  const dateline = date.toLocaleDateString('en-GB', {timeZone: 'UTC', dateStyle: 'long'});
  const top = (page, label) => {
    const row = add(page, 'div', 'top');
    add(row, 'span', '', label);
    add(row, 'i', '', dateline);
  };
  function foot(page, folio, target) {
    const row = add(page, 'div', 'foot');
    link(row, target, 'HotDay', 'logo');
    link(row, target, edition + '　/　' + number, 'label');
    link(row, target, folio, 'folio');
  }
  function scale(el, maxHeight, minFont) {
    let size = parseFloat(getComputedStyle(el).fontSize);
    while (el.scrollHeight > maxHeight || el.scrollWidth > el.clientWidth + 1) {
      if (size <= minFont) throw Error('封面文字超出版心，请缩短标题或期号');
      el.style.fontSize = (size -= 2) + 'px';
    }
  }
  async function picture(src) {
    if (!src) return null;
    const img = new Image();
    img.src = src;
    await img.decode();
    // Encode a print copy of large opaque illustrations. Keep the originals untouched.
    if (src.startsWith('data:image/png') && src.length > 1000000) {
      const canvas = document.createElement('canvas');
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      const ctx = canvas.getContext('2d');
      ctx.drawImage(img, 0, 0);
      const rgba = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
      let opaque = true;
      for (let i = 3; i < rgba.length; i += 4) {
        if (rgba[i] !== 255) { opaque = false; break; }
      }
      if (opaque) {
        img.src = canvas.toDataURL('image/jpeg', .93);
        await img.decode();
      }
    }
    return img;
  }
  const [art, ...images] = await Promise.all([issue.cover, ...articles.map(s => s.image)].map(picture));
  await document.fonts.ready;
  const cover = sheet(art ? 'illustrated' : 'typographic', 'cover');
  const band = add(cover, 'div', 'band');
  add(band, 'span', '', edition + '　／　' + day);
  add(band, 'span', '', dateline.toUpperCase());
  add(band, 'span', '', '第 ' + number + ' 期' + (issue.variant ? '　／　' + issue.variant : ''));
  const illustrated = issue.variant?.startsWith('D');
  const chief = illustrated || issue.variant?.startsWith('C');
  if (chief) {
    band.style.whiteSpace = 'nowrap';
    scale(band, 40, 13);
  }
  const mast = add(cover, 'div', 'mast', 'HotDay');
  add(mast, 'em', '', am ? 'am' : 'pm');
  scale(mast, 195, 100);
  if (art) {
    cover.append(art);
  } else {
    const mark = add(cover, 'div', 'mark');
    add(mark, 'i', '', english);
    const serial = add(mark, 'b', '', number);
    scale(serial, 335, 48);
  }
  const feature = add(cover, 'div', 'feature');
  const coverSection = articles[0].section;
  add(feature, 'div', 'eyebrow', coverSection === '封面故事' ? coverSection : '封面故事　／　' + coverSection);
  const headline = link(feature, '#story-1', articles[0].title, 'headline');
  // Prefer a natural clause boundary when a headline needs two lines.
  const clause = articles[0].title.match(/^(.{5,16}[，：？,] ?)(.{4,16})$/u);
  if (clause && box(headline).height > parseFloat(getComputedStyle(headline).lineHeight) * 1.5) {
    headline.replaceChildren(clause[1], document.createElement('br'), clause[2]);
  }
  // Balanced wrapping can put 美 and 元 on different lines. Keep short
  // amounts together without changing the searchable text of the headline.
  for (const node of Array.from(headline.childNodes)) {
    if (node.nodeType !== Node.TEXT_NODE) continue;
    const amountPattern = /\d[\d.,]{0,8} ?(?:亿|万)?(?:美元|欧元|英镑|日元|人民币|%|％)/gu;
    const divided = Array.from(node.data.matchAll(amountPattern)).some(match => {
      const range = document.createRange();
      range.setStart(node, match.index);
      range.setEnd(node, match.index + match[0].length);
      const rects = range.getClientRects();
      return rects.length && rects[rects.length - 1].top - rects[0].top > 20;
    });
    if (!divided) continue;
    const pieces = node.data.split(new RegExp('(' + amountPattern.source + ')', 'u'));
    node.replaceWith(...pieces.map((text, i) => {
      if (i % 2 === 0) return text;
      const amount = add(null, 'span', '', text);
      amount.style.whiteSpace = 'nowrap';
      return amount;
    }));
  }
  scale(headline, art ? 147 : 280, 22);
  if (!art && articles[0].deck) {
    const deck = add(feature, 'div', 'cover-deck', articles[0].deck);
    if (box(deck).height > 130) deck.remove(); // Full deck always appears in the article.
  }

  const pages = [], toc = [];
  let page, grid, col;
  function nextColumn() {
    if (col?.nextElementSibling) {
      col = col.nextElementSibling;
      return;
    }
    page = sheet('news', 'page-' + (pages.length + 1));
    pages.push(page);
    grid = add(page, 'div', 'grid');
    col = add(grid, 'div', 'col');
    add(grid, 'div', 'col');
  }
  const room = () => {
    const last = col.lastElementChild;
    return last ? box(col).bottom - box(last).bottom - parseFloat(getComputedStyle(last).marginBottom)
                : box(col).height;
  };
  function fits(el) {
    col.append(el);
    const ok = room() >= -0.1;
    el.remove();
    return ok;
  }
  function chartBlock(data, index) {
    const figure = add(null, 'figure', 'chart ' + data.kind);
    figure.dataset.paragraph = 'chart-' + index;
    const caption = add(figure, 'figcaption');
    add(caption, 'b', '', data.title);
    if (data.unit) add(caption, 'small', '', '单位　' + data.unit);
    const rows = add(figure, 'div', 'chart-rows');
    const values = data.rows.map(row => Number(row.value));
    if (data.matrix) {
      for (const [i, cells] of data.matrix.entries()) {
        const row = add(rows, 'div', 'chart-row matrix' + (i === 0 ? ' columns' : ''));
        for (const [j, text] of cells.entries()) add(row, j ? 'strong' : 'span', '', text);
      }
    } else if (data.kind === 'line') {
      // Year spacing was validated before printing. Preserve the raw data in searchable text.
      const svg = (parent, tag, attrs) => {
        const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
        for (const [key, val] of Object.entries(attrs)) node.setAttribute(key, val);
        parent.append(node);
        return node;
      };
      const plot = svg(rows, 'svg', {viewBox: '0 0 320 88', 'aria-hidden': 'true'});
      const low = Math.min(...values), high = Math.max(...values);
      const points = values.map((v, j) => [
        (j + .5) * 320 / values.length, high === low ? 44 : 75 - (v - low) * 62 / (high - low)]);
      for (const [x, y] of points) svg(plot, 'line', {x1: x, y1: y, x2: x, y2: 86, class: 'guide-line'});
      if (low < 0 && high > 0) {
        const y = 75 + low * 62 / (high - low);
        svg(plot, 'line', {x1: 8, y1: y, x2: 312, y2: y, class: 'zero-line'});
      }
      svg(plot, 'polyline', {points: points.map(p => p.join(',')).join(' ')});
      for (const [cx, cy] of points) svg(plot, 'circle', {cx, cy, r: 5});
      const yearRow = add(rows, 'div', 'year-row');
      const valueRow = add(rows, 'div', 'year-row');
      for (const r of data.rows) {
        add(yearRow, 'span', '', r.label);
        add(valueRow, 'strong', '', r.display);
      }
    } else {
      const low = Math.min(0, ...values), high = Math.max(0, ...values);
      const range = high - low || 1;
      rows.style.setProperty('--zero', (-low / range * 100) + '%');
      for (const {label, value, display} of data.rows) {
        const row = add(rows, 'div', 'chart-row' + (Number(value) < 0 ? ' negative' : ''));
        add(row, 'span', '', label);
        if (data.kind === 'bar') {
          const plot = add(row, 'div', 'plot');
          const bar = add(plot, 'i');
          bar.style.left = ((Math.min(0, Number(value)) - low) / range * 100) + '%';
          bar.style.width = (Math.abs(Number(value)) / range * 100) + '%';
        }
        add(row, 'strong', '', display);
      }
    }
    if (data.note) add(figure, 'div', 'chart-note', data.note);
    return figure;
  }
  function placeChart(figure, sources, id) {
    // The figure and any following credits must always travel as one block.
    for (;;) {
      col.append(figure);
      if (sources) col.append(sources);
      if (room() >= -0.1) return;
      figure.remove();
      sources?.remove();
      if (!col.firstChild && !page.querySelector('.lead')) throw Error('图表超出版心 ' + id);
      nextColumn();
    }
  }
  function fitsOpening(fragment) {
    col.append(fragment);
    const enough = box(fragment).height >= parseFloat(getComputedStyle(fragment).lineHeight) * 2.9;
    fragment.remove();
    return enough;
  }
  function begin(s, n, image, refs, figure) {
    const length = s.paragraphs.join('').length;
    const heading = add(null, 'header');
    heading.id = 'story-' + n;
    const label = add(heading, 'div', 'label');
    add(label, 'span', '', s.section);
    add(label, 'i', '', pad(n));
    add(heading, 'h2', '', s.title);
    if (s.deck) {
      const deck = add(heading, 'div', 'deck', s.deck);
      if (illustrated) {
        deck.style.textWrap = 'balance';
        deck.style.textAlign = 'left';
      }
    }
    for (;;) {
      const empty = !col.firstChild;
      const wide = empty && col === grid.firstChild && (n === 1 || length > 650 || s.section === '最后一页');
      heading.className = wide ? 'lead' : length < 550 ? 'mini' : '';
      if (wide) page.insertBefore(heading, grid);
      else col.append(heading);
      if (image) {
        if (illustrated) image.style.maxHeight = '330px';
        col.append(image);
      }
      if (n === articles.length && image && length < 900 && !figure) {
        // When only a few lines would spill, reduce the illustration on this
        // page and keep its aspect ratio. Never shrink the article type.
        const trial = s.paragraphs.map(text => add(col, 'p', '', text));
        col.append(refs);
        const limit = Math.floor(box(image).height + room());
        if (room() < 0 && limit >= (illustrated ? 210 : 126)) image.style.maxHeight = limit + 'px';
        trial.forEach(p => p.remove());
        refs.remove();
      }
      const probe = add(col, 'p', '', s.paragraphs[0]);
      const keepChart = figure && s.paragraphs.length === 1 && !empty && box(probe).height < 245;
      if (keepChart) col.append(figure);
      if (s.paragraphs.length === 1) col.append(refs);
      // Reserve room for a real paragraph fragment beneath an opening illustration.
      // A new column gets a fresh full-size image, even after a failed fit here.
      if (illustrated && image && room() < 0 && !empty) {
        const available = box(col).bottom - box(probe).top;
        const needed = !keepChart && s.paragraphs[0].length >= 48
          ? Math.min(-room(), 155 - available) : -room();
        if (needed > 0) image.style.maxHeight = Math.max(210, Math.floor(box(image).height - needed)) + 'px';
      }
      let ok = room() >= -0.1;
      const canSplit = !keepChart && s.paragraphs[0].length >= 48 && box(col).bottom - box(probe).top >= 104;
      probe.remove();
      figure?.remove();
      refs.remove();
      if (!ok && canSplit) {
        // Use the same punctuation and widow rules as the actual column split.
        if (illustrated && image) {
          const fragment = split(probe);
          ok = fragment && fitsOpening(fragment);
        } else ok = true;
      }
      if (ok) return;
      heading.remove();
      image?.remove();
      if (empty && col === grid.firstChild) throw Error('标题或导语超出版心 ' + s.id);
      nextColumn();
    }
  }

  // A paragraph may span any number of columns, even with no punctuation.
  // Choose a nearby sentence break when possible, otherwise a grapheme boundary.
  const segmenter = new Intl.Segmenter('zh', {granularity: 'grapheme'});
  function split(p) {
    const text = p.textContent;
    if (room() < 60 && col.lastElementChild) return null;
    const cuts = Array.from(segmenter.segment(text.slice(0, 4096)), v => v.index);
    const fragment = p.cloneNode(false);
    let lo = 0, hi = cuts.length;
    while (hi - lo > 1) {
      const mid = Math.floor((lo + hi) / 2);
      fragment.textContent = text.slice(0, cuts[mid]);
      if (fits(fragment)) lo = mid;
      else hi = mid;
    }
    // Avoid a lone final line and a line that begins with closing punctuation.
    lo = Math.min(lo, cuts.length - 24);
    if (lo < 24) return null;
    // A decimal point is not a sentence boundary. Keep figures such as
    // 9.5% and 2,000 together when manually spilling into another column.
    const inFigure = i => /[0-9.,]/.test(text[cuts[i] - 1]) &&
      /[0-9%％]/.test(text[cuts[i]]);
    // CSS cannot protect a word when we turn a paragraph into two DOM
    // nodes. The fit probe can end inside a word even when the real line
    // would wrap the entire word. Exclude those boundaries before slicing.
    let boundary = i => !inFigure(i);
    if (compact) {
      const spans = [];
      for (const m of text.matchAll(/[A-Za-z0-9]+(?:[.,'’\u2010\u2011-][A-Za-z0-9]+)*[%％]?/gu)) {
        if (m.index > cuts[lo]) break;
        if (m[0].length > 1) spans.push([m.index, m.index + m[0].length]);
      }
      boundary = i => {
        const offset = cuts[i];
        return !spans.some(([a,b]) => a < offset && offset < b) &&
          !/[”’）》」』】。，！？、；：,.!?;:%％]/u.test(text.slice(offset).trimStart()[0] || '') &&
          !/[“‘（《「『【]/u.test(text.slice(0, offset).trimEnd().at(-1) || '');
      };
    }
    const nearby = Math.max(24, lo - 32);
    for (let i = lo; i >= nearby; i--) {
      if (boundary(i) && /[。！？，、；：.?!,; ]/.test(text[cuts[i] - 1]) && !/[”’）》」]/.test(text[cuts[i]])) {
        lo = i;
        break;
      }
    }
    const fitted = lo;
    while (lo > 0 && (!boundary(lo) || /[”’）》」。，！？、；：,.!?]/.test(text[cuts[lo]]))) lo--;
    // A token longer than an entire column still has to make progress.
    if (compact && !lo && !col.firstChild) lo = fitted;
    if (!lo) return null;
    fragment.textContent = text.slice(0, cuts[lo]);
    if (!fits(fragment)) return null;
    p.textContent = text.slice(cuts[lo]);
    p.className = 'continued';
    return fragment;
  }

  // Leave the final scene in one column. On a dedicated closing page prefer
  // a natural paragraph break, balancing the left illustration with the right text.
  function closingBreak(story, refs) {
    const left = col, right = col.nextElementSibling;
    if (!right || right.firstChild || story.paragraphs.length > 12) return -1;
    const trial = story.paragraphs.map(text => add(right, 'p', '', text));
    right.append(refs);
    let best = -1, difference = Infinity;
    for (let i = 1; i < trial.length; i++) {
      left.append(trial[i-1]);
      col = left;
      const a = room();
      if (a < 0) break;
      col = right;
      const b = room();
      if (b >= 0 && Math.abs(a-b) < difference) {
        best = i;
        difference = Math.abs(a-b);
      }
    }
    trial.forEach(p => p.remove());
    refs.remove();
    col = left;
    return best;
  }

  nextColumn();
  for (const [i, story] of articles.entries()) {
    if (i && i === articles.length - 1 && story.section === '最后一页' && grid.querySelector('p')) {
      col = grid.lastElementChild;
      nextColumn();
      // Reserve the full text size and tighten only the whitespace on long endings.
      if (story.paragraphs.join('').length > 560) page.classList.add('long-closing');
    }
    const refs = add(null, 'div', 'sources', '原文　');
    for (const [j, source] of story.sources.entries()) {
      if (j) refs.append(' · ');
      link(refs, source.url, source.name + (source.date ? ' ' + source.date : ''));
    }
    const figure = story.chart && chartBlock(story.chart, i);
    begin(story, i + 1, images[i], refs, figure);
    const turn = illustrated && i === articles.length - 1 && story.section === '最后一页' &&
      !figure && images[i] && page.querySelector('.lead') ? closingBreak(story, refs) : -1;
    const start = pages.length;
    const single = story.paragraphs.length === 1;
    const chartAfter = Math.max(1, Math.min(story.chart_after || 2, story.paragraphs.length - 1));
    for (const [j, text] of story.paragraphs.entries()) {
      if (j === turn) nextColumn();
      const p = add(null, 'p', '', text);
      p.dataset.paragraph = i + '-' + j;
      const last = j === story.paragraphs.length - 1 && !(figure && single);
      for (;;) {
        col.append(p);
        if (last) col.append(refs);
        if (room() >= -0.1) break;
        p.remove();
        refs.remove();
        // Do not strand a short source paragraph, or half of the sentence
        // that explains a chart, on the far side of a column break.
        const beforeChart = figure && j + 1 === chartAfter;
        const keepWhole = compact && ((last && !figure) || beforeChart) && text.length <= 90 &&
          col.firstChild && !col.lastElementChild.matches('header,img') && !p.classList.contains('continued');
        const fragment = keepWhole ? null : split(p);
        if (fragment) col.append(fragment);
        else if (!col.firstChild || col.lastElementChild.matches('header,img')) {
          throw Error('段落或来源超出版心 ' + story.id);
        }
        nextColumn();
      }
      if (figure && j + 1 === chartAfter) placeChart(figure, single ? refs : null, story.id);
    }
    toc.push({id: story.id, start, end: pages.length});
  }

  // Insert the contents after real folios are known. Each row can wrap.
  const contents = [];
  let list;
  function newContents() {
    const n = contents.length + 1;
    const p = sheet('contents', 'toc-' + n);
    contents.push(p);
    root.insertBefore(p, pages[0]);
    top(p, edition + '　／　第 ' + number + ' 期');
    const title = add(p, 'div', 'toc-title');
    add(title, 'h2', '', '本期目录');
    add(title, 'i', '', 'Contents');
    list = add(p, 'div', 'toc-list');
    add(p, 'div', 'guide', '点标题读正文，点页脚回目录。文末的蓝色链接可打开原始资料。');
    foot(p, '目录 ' + n, '#cover');
  }
  newContents();
  const rows = toc.map((entry, i) => {
    const row = link(list, '#story-' + (i + 1), '', 'toc-row');
    add(row, 'i', '', pad(i + 1));
    const title = add(row, 'b', '', articles[i].title);
    add(row, 'small', '', articles[i].section);
    add(row, 'strong', '', pad(entry.start));
    const clause = title.textContent.match(/^(.{6,24}[，：？,] ?)(.{5,24})$/u);
    if (clause && box(title).height > parseFloat(getComputedStyle(title).lineHeight) * 1.5) {
      const height = box(title).height;
      title.replaceChildren(clause[1], document.createElement('br'), clause[2]);
      if (box(title).height > height) title.textContent = articles[i].title;
    }
    return row;
  });
  // Use measured row heights, not a fixed count. Among page breaks with the
  // fewest sheets, minimize squared unused height to prevent a sparse last page.
  const capacity = Math.floor(box(list).height) - 1;
  const heights = rows.map(row => box(row).height);
  const plans = [{pages: 0, cost: 0}];
  for (let end = 1; end <= rows.length; end++) {
    let used = 0, best;
    for (let start = end - 1; start >= 0; start--) {
      used += heights[start];
      if (used > capacity) break;
      const pages = plans[start].pages + 1;
      const cost = plans[start].cost + (capacity - used) ** 2;
      if (!best || pages < best.pages || (pages === best.pages && cost < best.cost)) {
        best = {pages, cost, start, end, used};
      }
    }
    if (!best) throw Error('目录条目超出版心 ' + toc[end - 1].id);
    plans.push(best);
  }
  const groups = [];
  for (let plan = plans.at(-1); plan.pages; plan = plans[plan.start]) groups.unshift(plan);
  const extra = Math.min(14, ...groups.map(g => (capacity - g.used) / (g.end - g.start)));
  for (const {start, end} of groups) {
    if (start) newContents();
    list.style.setProperty('--toc-extra', Math.floor(extra * 16) / 16 + 'px');
    for (let i = start; i < end; i++) {
      list.append(rows[i]);
      toc[i].toc_page = contents.length;
    }
  }
  for (const [i, p] of pages.entries()) {
    const first = toc.findIndex(s => s.end >= i + 1);
    const last = toc.findLastIndex(s => s.start <= i + 1);
    const section = articles[first].section;
    const other = articles[last].section;
    top(p, section + (section === other ? '' : '　／　' + other));
    foot(p, pad(i + 1), '#toc-' + toc[first].toc_page);
  }
  const back = sheet('', 'back');
  const strip = add(back, 'div', 'band');
  add(strip, 'span', '', '今日热榜　／　' + edition);
  add(strip, 'span', '', english + '　/　' + number);
  if (art) back.append(art.cloneNode());
  else add(back, 'i', 'back-mark', am ? 'am' : 'pm');
  add(back, 'div', 'farewell', am ? '今晚见。' : '明早见。');
  add(back, 'div', 'mast', 'HotDay');
  const tail = add(back, 'div', 'band');
  link(tail, '#cover', '回到封面');
  add(tail, 'span', '', dateline);
  link(tail, '#toc-1', '本期目录');
  await Promise.all(Array.from(document.images, img => img.decode()));
  await document.fonts.ready;

  for (const el of root.querySelectorAll('section, .col, .toc-list, .top, .band, .toc-row, .mast, .chart')) {
    if (el.scrollWidth > el.clientWidth + 1 || (!el.matches('.mast') && el.scrollHeight > el.clientHeight + 1)) {
      throw Error('印刷区域溢出 ' + el.closest('section').id + ' ' + el.className + ' ' + (el.scrollWidth-el.clientWidth) + 'x' + (el.scrollHeight-el.clientHeight));
    }
  }
  for (const p of root.querySelectorAll('.news, .contents')) {
    const bottom = box(p.querySelector('.foot')).top;
    const body = p.querySelector('.grid, .guide');
    if (box(body).bottom > bottom - 6 || box(p.querySelector('.top')).bottom > box(p.querySelector('.lead, .grid, .toc-title')).top - 6) {
      throw Error('正文侵入页眉或页脚 ' + p.id);
    }
  }
  for (const a of root.querySelectorAll('a[href^="#"]')) {
    if (!document.getElementById(a.hash.slice(1))) throw Error('无效的跳转目标 ' + a.hash);
  }
  const printedSources = Array.from(root.querySelectorAll('.sources'));
  for (const [i, story] of articles.entries()) {
    const links = printedSources[i]?.querySelectorAll('a');
    if (links?.length !== story.sources.length ||
        story.sources.some((s, j) => new URL(s.url).href !== links[j].href)) {
      throw Error('原文链接缺失或顺序不符 ' + story.id);
    }
  }
  // Measure actual typeset lines after pagination and font loading.
  if (chief) {
    const lines = el => Math.round(box(el).height / parseFloat(getComputedStyle(el).lineHeight));
    toc[0].cover_lines = lines(headline);
    for (const [i, entry] of toc.entries()) {
      if (images[i]) entry.image_page = pages.indexOf(images[i].closest('section')) + 1;
      if (illustrated && images[i]) {
        const opening = images[i].nextElementSibling;
        if (entry.image_page !== entry.start || opening?.dataset.paragraph !== i + '-0') {
          throw Error('标题、插图和首段未在同页相邻排印 ' + entry.id);
        }
        entry.image_height_px = Math.round(box(images[i]).height);
        entry.opening_lines = lines(opening);
      }
      const parts = pages[entry.end - 1].querySelectorAll('p[data-paragraph^="' + i + '-"]');
      entry.end_lines = Array.from(parts).reduce((total, p) => total + lines(p), 0);
    }
    for (const [i, p] of pages.entries()) {
      for (const part of p.querySelectorAll('p.continued')) {
        if (lines(part) === 1) {
          const story = Number(part.dataset.paragraph.split('-')[0]);
          toc[story].lonely_line_page ??= i + 1;
        }
      }
    }
  }
  const readback = pages.map(p => ({
    parts: Array.from(p.querySelectorAll('p, .chart'), el => [el.dataset.paragraph, el.textContent]),
    urls: Array.from(p.querySelectorAll('.sources a'), a => a.href),
  }));
  return {toc, readback, toc_pages: contents.length, body_pages: pages.length, total_pages: root.children.length};
};
