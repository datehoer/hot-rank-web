"""Render a standalone preview or a MIME newsletter, without modifying the trial outbox."""
import base64
from datetime import date
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from html import escape
from urllib.parse import urlsplit

INK = '#11243e'
RED = '#b7321e'
PAPER = '#ffedc9'
SERIF = "Georgia,'Times New Roman','Songti SC','Noto Serif CJK SC',serif"
FONT = "-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',Arial,sans-serif"
TABLE = '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="border-collapse:collapse">'


def link(url, label, color=INK):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None:
        raise ValueError('invalid article URL')
    return (f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer" '
            f'style="color:{color};text-decoration:none">{escape(label)}</a>')


def render(digest, metrics, images, summary=(), *, reader_intro=None, reader_links=()):
    """Share only the masthead and article layout with the public edition."""
    n = metrics['number']
    items = digest['items']
    if (not items or len(items) != metrics['articles'] or
            any(metrics[k] != digest[k] for k in ('number', 'slot', 'date'))):
        raise ValueError('wrong digest for this issue')
    am = metrics['slot'] == 'morning'
    edition, suffix = ('早刊', 'am') if am else ('晚刊', 'pm')
    day = date.fromisoformat(metrics['date'])
    weekday = '一二三四五六日'[day.weekday()]
    stamp = f'{day:%Y.%m.%d}　星期{weekday}'
    title = f'HotDay 全球{edition} · 第 {n} 期'
    if reader_intro is None:
        intro = f"{len(items)} 条新闻，{metrics['pages']} 页完整杂志见 PDF 附件。"
        reading_note = f"本期共 {len(items)} 条新闻，点击标题或来源即可阅读原文。"
    else:
        intro = reader_intro
        reading_note = reader_intro
    plain = [title, stamp, intro, '']
    html = [f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title>
<style>
body,table,td{{-webkit-text-size-adjust:100%}} img{{border:0;display:block}} a:hover{{text-decoration:underline!important}}
@media screen and (min-width:960px){{
.feature{{font-size:38px!important}} .leadtext{{font-size:19px!important}}
.leadpad{{padding-left:4%!important}} .headline{{font-size:22px!important}}
}}
@media screen and (max-width:880px){{
.story{{display:block!important;width:100%!important;padding:0!important}}
}}
@media screen and (max-width:600px){{
.pad{{padding-left:20px!important;padding-right:20px!important}}
.mast{{font-size:62px!important;line-height:76px!important;letter-spacing:-5px!important}}
.suffix{{font-size:30px!important;letter-spacing:-2px!important}}
.stack{{display:block!important;width:100%!important;padding:0!important}}
.lead{{padding-top:18px!important}} .feature{{font-size:27px!important;line-height:1.34!important}}
.num{{width:34px!important}} .meta{{font-size:11px!important}} .headline{{font-size:19px!important}}
}}
</style></head>
<body style="margin:0;background:#fffefa;color:{INK};font-family:{FONT}">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;mso-hide:all">{escape(items[0]['sentence'])}　{escape(intro)}</div>
{TABLE}<tr><td align="center">

<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;table-layout:fixed;background:#fffefa;text-align:left;font-family:{FONT};color:{INK}">
<tr><td class="pad" bgcolor="{PAPER}" style="padding:21px 3% 28px">
{TABLE}<tr style="font-size:12px;font-weight:bold;line-height:24px">
<td class="meta" style="border-bottom:1px solid {INK}">全球{edition}　/　{stamp}</td>
<td class="meta" align="right" style="border-bottom:1px solid {INK};font-family:Georgia,serif;letter-spacing:1px">Nº {n}</td>
</tr></table>
<div class="mast" style="text-align:center;font:700 94px/110px {SERIF};letter-spacing:-7px;padding:2px 0 14px">HotDay<i class="suffix" style="font-size:46px;line-height:1;letter-spacing:-3px;color:{RED}">&nbsp;{suffix}</i></div>"""]
    section = None
    left = True
    for idx, item in enumerate(items, 1):
        sources = item['sources']
        if not sources:
            raise ValueError('each story needs a source')
        href = sources[0]['url']
        heading = link(href, item['title'].replace(', ', '，'))
        sentence = escape(item['sentence'])
        source_links = '　'.join(link(s['url'], s['name'] + ' ↗', RED) for s in sources)
        if section != item['section']:
            section = item['section']
            plain.append('【' + section + '】')
        plain.extend([item['title'], item['sentence'],
                      *(s['name'] + ' ' + s['url'] for s in sources), ''])
        label = escape(section)
        if idx == 1:
            lead = '封面故事' if reader_intro is not None and label == '封面故事' else '封面故事　/　' + label
            image = ''
            if 'cover' in images:
                image = (f'<td width="36%" valign="middle" align="center" class="stack">'
                         f'<a href="{escape(href)}" target="_blank" rel="noopener noreferrer">'
                         f'<img src="{images["cover"]}" width="392" alt="第 {n} 期封面插画" '
                         'style="display:block;width:100%;max-width:440px;height:auto;border:0"></a></td>')
            pad = 'class="stack leadpad" style="padding-left:24px"' if image else ''
            html.append(f"""{TABLE}<tr>{image}
<td {pad} valign="middle">
<div class="lead" style="color:{RED};font-size:13px;font-weight:bold;letter-spacing:1px">01　/　{lead}</div>
<h1 class="feature" style="margin:14px 0;font:bold 29px/1.34 {SERIF}">{heading}</h1>
<p class="leadtext" style="margin:0 0 14px;max-width:48em;font-size:16px;line-height:1.7;color:#364453">{sentence}</p>
<div style="font-size:14px;line-height:24px;font-weight:bold;color:{RED}">阅读原文　{source_links}</div></td>
</tr></table></td></tr>
<tr><td class="pad" style="padding:0 3%">
<div style="font-size:13px;color:#5e6570;line-height:1.7;padding:18px 0">{escape(reading_note)}</div>""")
            continue
        if idx == 2 or item['section'] != items[idx-2]['section']:
            html.append(f'<h2 style="border-top:3px solid {INK};margin:0;padding:14px 0 12px;font:bold 23px/1.4 {SERIF}">{label}</h2>')
        end = idx == len(items) or items[idx]['section'] != section
        if left:
            html.append(TABLE + '<tr>')
        if left and end:
            cell = '<td valign="top" colspan="2">'
        else:
            side = 'right' if left else 'left'
            cell = f'<td class="story" valign="top" width="48%" style="padding-{side}:2%">'
        html.append(f"""{cell}{TABLE}<tr>
<td valign="top" width="44" class="num" style="padding-top:18px;border-top:1px solid #dad8cf;color:{RED};font:italic bold 19px/1.5 Georgia,serif">{idx:02}</td>
<td valign="top" style="padding:18px 0 21px;border-top:1px solid #dad8cf">
<h3 class="headline" style="margin:0;font-size:20px;line-height:1.45;font-weight:bold">{heading}</h3>
<p style="margin:7px 0;color:#404b58;font-size:16px;line-height:1.75">{sentence}</p>
<div style="font-size:14px;font-weight:600;line-height:24px">{source_links}</div></td></tr></table></td>""")
        if not left or end:
            html.append('</tr></table>')
            left = True
        else:
            left = False
    if reader_intro is not None:
        # Never include the trial summary, production metrics or private footer in reader mail.
        plain.extend(f'{label}  {url}' for label, url in reader_links)
        html.append(f'</td></tr><tr><td class="pad" bgcolor="{PAPER}" '
                    'style="padding:24px 3%;font-size:16px;line-height:2.4;font-weight:bold">')
        for label, url in reader_links:
            html.append(f'<span style="display:inline-block;margin-right:18px">{link(url, label, RED)}</span>')
        html.append('</td></tr></table></td></tr></table></body></html>')
        return '\n'.join(plain), '\n'.join(html)
    cost = f"制作耗时 {metrics['elapsed_s']/60:.1f} 分钟 · 模型费用 ${metrics['usd']:.6f}"
    if metrics['pending']:
        cost += f"（另有 {metrics['pending']} 笔待核）"
    if summary:
        plain.extend([*summary, ''])
        html.append(f'<div style="border-top:3px solid {INK};padding:20px 0;line-height:1.9">'
                    + '<br>'.join(escape(line) for line in summary) + '</div>')
    notices = '<br>'.join(escape(w) for w in metrics['warnings'])
    if notices:
        notices += '<br>'
    plain.extend([cost, *metrics['warnings']])
    html.append(f"""</td></tr><tr><td class="pad" bgcolor="{PAPER}" style="padding:24px 3%">
{TABLE}<tr><td width="58" valign="middle"><img src="{images['avatar']}" width="44" height="44" alt="HotDay" style="border-radius:50%"></td>
<td style="font-size:14px;line-height:1.8"><b>HotDay 全球{edition}　/　第 {n} 期</b><br>随信附上 {metrics['pages']} 页完整版 PDF</td></tr></table>
<div style="border-top:1px solid #cbbd9f;margin-top:16px;padding-top:13px;color:#5d5141;font-size:12px;line-height:1.8">北京时间 {metrics['cutoff'][11:16]} 截稿 · {cost}<br>{notices}内部试读版</div>
</td></tr></table></td></tr></table></body></html>""")
    return '\n'.join(plain), '\n'.join(html)


def preview_message(digest, metrics, pdf, cover, avatar, sender, recipient, *, summary=()):
    """Build an unsent sample with one plain body, one related HTML part and one PDF."""
    if not pdf.startswith(b'%PDF') or (cover and not cover.startswith(b'\xff\xd8')) or not avatar.startswith(b'\x89PNG'):
        raise ValueError('invalid magazine assets')
    images = {'cover': (cover, 'jpeg')} if cover else {}
    images['avatar'] = (avatar, 'png')
    identifiers = {k: make_msgid(domain=sender.split('@')[-1]) for k in images}
    plain, html = render(digest, metrics, {k: 'cid:' + v[1:-1] for k, v in identifiers.items()}, summary)
    msg = EmailMessage()
    msg['From'] = formataddr(('HotDay 全球早晚刊', sender))
    msg['To'] = recipient
    msg['Date'], msg['Message-ID'] = formatdate(), make_msgid(idstring='hotday-' + metrics['number'], domain=sender.split('@')[-1])
    msg['Subject'] = f"{plain.splitlines()[0]}｜{digest['items'][0]['title'][:48]}"
    if metrics['number'] == '009':
        msg.replace_header('Subject', str(msg['Subject']) + '（HTML 试读）')
    msg.set_content(plain)
    msg.add_alternative(html, subtype='html')
    related = msg.get_payload()[-1]
    for key, (data, subtype) in images.items():
        related.add_related(data, maintype='image', subtype=subtype, cid=identifiers[key], disposition='inline')
    msg.add_attachment(pdf, maintype='application', subtype='pdf',
                       filename=f"HotDay-{metrics['number']}-{metrics['date']}.pdf")
    return msg


def browser_preview(msg):
    """Use the exact message HTML and inline assets for a self-contained browser proof."""
    html = msg.get_body(('html',)).get_content()
    for part in msg.walk():
        if part.get_content_maintype() == 'image':
            src = 'data:' + part.get_content_type() + ';base64,' + base64.b64encode(part.get_content()).decode()
            html = html.replace('cid:' + part['Content-ID'][1:-1], src)
    return html
