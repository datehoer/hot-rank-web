#!/usr/bin/env python3
"""HotDay 付印前的中文复读提示。只读文件，不替换文字，不给文风打分。

Adapted from Human Writing 1.2.0, check_prose.py (MIT; see ../LICENSE).
"""

import argparse
import json
from datetime import date, datetime
import re
import sys
from bisect import bisect_right
from decimal import Decimal
from pathlib import Path

# Narrower than upstream. Do not force a sentence length distribution, ban
# punctuation or remove connectives just because several of them occur.
RULES = [
    (r"(?:大家|用户|会员|消费者|网友)(?:一起)?投了?[^，。！？\n]{1,9}(?:天|周|星期|个月)的票",
     "投票时长", "说明谁参与投票，活动持续多久。"),
    (r"(?:给|替)[^，。！？\n]{1,14}想(?:了|出|个|两|几|一|三|\d)[^，。！？\n]{0,8}(?:吃法|口味|喝法)",
     "产品研发", "核实是设计吃法、研发配方还是推出新品，选择确切的动词。"),
    (r"一(?:碗|杯|份|款)[^，。！？\n]{1,14}的，(?:另)?一(?:碗|杯|份|款)[^，。！？\n]{1,14}的[。！？]",
     "省略品类", "读者能否分清试做的样品和候选产品？"),
    (r"(?:赢了|胜出)[，。]\s*(?:限量|正式|即将|随后)?(?:上市|发售|开卖)",
     "上市主体", "补足获选的口味、上市的产品和发布方，确认是否已经发售。"),
    (r"(?:再跑一遍|换个玩法|换个规矩|改变的是.{0,12}的规矩|把有关[^，。！？\n]{4,30}的(?:线索|消息|信息))",
     "实验经过", "直接写出谁调整了什么条件、哪条消息来自哪里、哪组结果发生变化。"),
    (r"(?:这回|这下|这一回|头一次|上回)[^，。！？\n]{0,12}(?:认对了|认错了|猜中了|搞定了|答对了)",
     "结果表述", "核对比较的两组对象、数量和变化。优先写明具体的实验结果。"),
    (r"(?:模拟|预测|问卷|预印本|相关性)[^。！？\n]{0,30}(?:足以证明|充分证明|证实了|必然导致)",
     "证据范围", "模拟、预测或观察结果能否支持实际效果或因果判断？"),
    (r"(?:先说结论|说白了|说穿了|众所周知|值得注意的是|总而言之|综上所述|让我们拭目以待)",
     "套话", "删去提示语之后，句子能否直接交代事实？"),
    (r"(?:赋能|降本增效|底层逻辑|认知跃迁|价值闭环|打开想象空间|组合拳|抓手)",
     "抽象概括", "如非必要的原话，改用具体动作、金额或可核实的结果。"),
    (r"(?:看似[^，。！？\n]{1,36}，实则|并?不是[^。！？\n]{1,50}而是|与其说[^。！？\n]{1,40}不如说)",
     "刻意转折", "判断是否真的要澄清一个已出现的误解。"),
    (r"(?:你有没有想过|事情还得从[^。！？\n]{1,35}说起|我翻(?:出|到|了)|我最想(?:知道|问|看))",
     "叙述视角", "报道可直接进入事实。若保留第一人称，确认经历和发言者。"),
    (r"(?:我|我们|本刊|本报记者)(?:刚刚|曾经|亲自|亲身|实际|也)?(?:试吃|实测|试驾|走访|亲历|采访了)",
     "亲历归属", "核查实际采访或体验者，外媒经历须归给原报道。"),
]
CHECKS = [(re.compile(pattern), label, note) for pattern, label, note in RULES]
HANGUL = re.compile(r'[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af\ua960-\ua97f\ud7b0-\ud7ff\uffa0-\uffdc]+')
NAME_NOTE = '核对完整专名。采用有据可查的中文名、正式英文名或明确身份，勿保留韩文字母或半截音译。'
PERCENT = r"(\d+(?:\.\d+)?)\s*[%％]"
RATE_CHANGE = re.compile(
    rf"(?:从|由)\s*{PERCENT}\s*(?:上升|下降|提高|降低|增|降|升)?(?:至|到)\s*{PERCENT}"
    rf"，(?:上升|下降|增长|增加|提高|减少|降低)了?\s*{PERCENT}"
)


def mask_non_prose(text):
    """Keep line positions intact in Markdown and in HotDay source files."""
    def mask(match):
        return re.sub(r"[^\n]", " ", match.group())

    for pattern in (
        r"(?s)\A---[ \t]*\n.*?\n---[ \t]*(?=\n|$)",
        r"(?ms)^[ \t]*```[^\n]*\n.*?^[ \t]*```[^\n]*",
        r"`[^`\n]*`|\]\([^\n)]*\)|https?://[^\s)>]+",
        r"(?m)^[ \t]*\|.*\|[ \t]*$",
        r"(?m)^[!~][^\n]*\|[^\n]*$",
        r"“[^”\n]*”|「[^」\n]*」|『[^』\n]*』",
    ):
        text = re.sub(pattern, mask, text)
    return text


DATE = r"(?:(?P<year>20\d\d)\s*年\s*)?(?P<month>\d{1,2})\s*月\s*(?P<day>\d{1,2})\s*[日号]"
FUTURE = re.compile(r"(?:(?P<will>将(?:在|于)?)\s*)?" + DATE
                    + r"(?P<after>[^。！？；，\n]{0,24}?)"
                    + r"(?:正式)?(?:上市|开售|发售|上线|下线|推出|开幕|启用|开放|生效|举行|开通|发布|启动|交付|执行|停运|实施)")
DATE_LEAD = re.compile(r"^\s*(?:在|据)?(?:20\d\d\s*年(?:\s*\d{1,2}\s*月)?|\d{1,2}\s*月\s*\d{1,2}\s*[日号])")
DEFERRED = re.compile(r"(?:原定|原计划|当时|此前|曾称|曾计划|曾宣布|曾表示|一度|彼时|延期|改期|取消|推迟)")
STRIKE = re.compile(r"(?:罢工.{0,10}(?:推迟|延期)|(?:推迟|延期).{0,8}罢工)")
NEG_NOTICE = re.compile(r"(?:尚未|还没|未曾|没有).{0,16}(?:罢工)?通知|"
                        r"(?:not|n['’]t|yet to|no)\b.{0,60}\b(?:strike )?notice\b", re.I)
REVISE = {'产品研发', '投票时长', '省略品类', '上市主体', '实验经过', '结果表述', '证据范围',
          '标题省略', '来源套语', '编者式收尾',
          '亲历归属', '变化单位', '套话', '导语重复', '人数口径', '试用阶段', '流程归因',
          '数字缺据', '高度表述', '缺少通知', '冲突时间', '证据外推', '比较口径', '归因主体', '末段复述'}


def temporal(line, cutoff):
    """A date-only deadline stays open all day. Never infer launch from elapsed time."""
    for m in FUTURE.finditer(line):
        if not m['will']:
            # A disposal construction such as “将它描述为公开发布” carries no future tense.
            # Match 将 only when it directly modifies the event or its time/place.
            after = re.sub(r'\s+', '', m['after'])
            if not re.search(r'将(?:会|正式|开始|首次|公开|陆续|全面|分批|同步|如期|率先|对外|'
                             r'面向公众|于.{1,8}|在.{1,10}|向.{1,8})?$', after):
                continue
        prefix = re.split(r'[。！？；]', line[:m.start()])[-1][-32:]
        if DEFERRED.search(prefix + m['after']):
            continue
        year = int(m['year'] or cutoff.year)
        month = int(m['month'])
        if not m['year'] and cutoff.month - month > 6:
            year += 1
        try:
            event = date(year, month, int(m['day']))
        except ValueError:
            yield '日期无效', m.group(), '核对来源中的年、月和日。'
            continue
        if event < cutoff:
            label = '预告已过期' if m['year'] or (cutoff - event).days < 60 else '冲突时间'
            yield label, m.group(), '预告日期早于截稿日。仅有预告时交代原定安排，不推断是否已发生。'


def _facts(text, evidence):
    """Match a limited number of source distinctions. Only inspect cited material."""
    if not evidence:
        return
    if '폐업' in evidence and '휴업' not in evidence and re.search('停业登记|暂停营业|停业申报|停业企业', text):
        yield '经营状态', '核对韩文 폐업 的含义，区分结束经营和暂停营业。'
    if '휴업' in evidence and '폐업' not in evidence and re.search('结业|永久停业|结束经营', text):
        yield '经营状态', '韩文 휴업 可能只是暂停营业，核对经营状态。'
    if (STRIKE.search(text) and NEG_NOTICE.search(evidence)
            and not re.search(r'\b(?:postponed|deferred|delayed)\b|宣布延期', evidence, re.I)):
        yield '缺少通知', '区分未发通知与已宣布延期。核对是否有确定的延期决定和原定日期。'
    if (re.search(r'\benroll?ment\b', evidence, re.I)
            and not re.search(r'first.year|freshm[ae]n|new(?:ly)? enroll|first.time', evidence, re.I)
            and re.search(r'入学人数|招生人数|新生人数', text)):
        yield '人数口径', '核对 enrollment 统计的是在读学生还是当年入学的新生。'
    if (re.search(r'proof.of.concept|prototype|概念验证', evidence, re.I)
            and re.search('供企业试用|已投入商用|已向客户开放|已正式商用', text)):
        yield '试用阶段', '原型验证不直接证明已有客户试用或已经商用。'
    if re.search('(?:六层|[0-9]+层)(?:隔音墙|围墙)', text) and re.search(r'\bstor(?:y|ey)\b', evidence, re.I):
        yield '高度表述', '原文中的楼层数可能形容高度。核对围墙实际围住的设施。'
    if re.search('无需安装|不必另装|不用下载', text) and not re.search(
            r'(?:without|no |needn|install|download|无需|免安装|不用|不必|설치)', evidence, re.I):
        yield '证据外推', '给出电话等使用渠道并不能证明免安装，请核对原话。'
    if re.search('模型(?:识别出|找出|检出)', text) and re.search(
            r'pipeline|post.processing|regex|regular expression|整套流程', evidence, re.I):
        yield '流程归因', '核对结果属于单个模型还是含校验和后处理的完整流程。'
    if (re.search(r'(?:同比.{0,35}环比|环比.{0,35}同比)', text)
            and re.search(r'因此|可见|这说明|这表明|这意味着|相比之下|由此', text)):
        yield '比较口径', '月度和年度比较的基期不同，不凭两种增速直接推导趋势。'
    if (re.search(r'\b(?:alleged|alleges|argued|contends|claims|according to)\b', evidence, re.I)
            and re.search('法院裁定|法院判决|已证明|居民不能自行|认定违法', text)
            and not re.search('声称|主张|辩称|据称|诉称|指控|认为', text)):
        yield '归因主体', '回查这是当事人的主张、报道的转述还是法院裁定，保留说话人。'
    for n in sorted(set(re.findall(r'(?<![\d.])(\d+\.\d+)\s*[%％]', text))):
        if not re.search(r'(?<![\d.])' + re.escape(n) + r'(?!\d)', evidence.replace(',', '.')):
            yield '数字缺据', f'引用的段落未见 {n} 这个数值。给出支持它的原文段号或可复算的口径。'


COMPANIES = json.loads((Path(__file__).resolve().parents[1] / 'references' / 'companies.json')
                       .read_text(encoding='utf-8'))


def company_names(material):
    """Only return verified names where the Korean source and any required context match."""
    return [company for company in COMPANIES if company['original'] in material
            and (not company.get('context') or any(term in material for term in company['context']))]


def review_story(story, evidence, cutoff, previous=()):
    """Return data for a single bounded revision. Position 0 is the headline."""
    found = []
    paragraphs = story['paragraphs']
    refs = story.get('refs', [])
    texts = [story['title'], *paragraphs]

    def add(index, label, excerpt, note):
        level = ('block' if label in {'经营状态', '预告已过期', '日期无效', '罢工状态', '引用错位', '混写专名', '专名拼写'}
                 else 'revise' if label in REVISE else 'note')
        found.append(dict(position=index, label=label, level=level, excerpt=excerpt[:90], note=note))

    for _, line, label, excerpt, note in review('\n'.join(texts), cutoff=cutoff):
        add(line - 1, label, excerpt, note)
    if re.search(r'融资推进|迎来新变化|或将有望|都要守$|前景待确认$|为何有.{1,6}之别$|'
                 r'给.{1,15}考.{1,9}$|(?:公司|集团)融资加速|预计花费增至约', story['title']):
        add(0, '标题省略', story['title'], '把压缩的名词和动作还原成能念通的句子。说清谁在做什么、具体变化是什么。')
    for pos, text in enumerate(paragraphs, 1):
        if re.search(r'按[^。！？\n]{1,36}在\s*20\d\d\s*年.{1,12}日的报道', text):
            add(pos, '来源套语', text[:88], '保留消息来源，避免把媒体、刊发时间都堆在主句前。区分报道日期和事发日期。')
    last = paragraphs[-1]
    if re.search(r'(?:现有(?:报道|资料|数据)|报道列出的是|(?:报道|材料|数据|汇总数字)[^。！？]{0,16}'
                 r'(?:还?没有(?:确认|给出|解释|说明|披露)|未(?:给出|说明|确认)))'
                 r'[^。！？]{0,85}[。！？]?$|这反映的是[^。]{3,40}并非[^。]{1,28}。?$', last):
        add(len(paragraphs), '编者式收尾', last[-90:],
            '检查末句是否在评论材料缺什么。重要限定移到对应事实旁，保留必要归属，删掉无依据的追问。')
    if (DATE_LEAD.match(paragraphs[0]) and previous and DATE_LEAD.match(previous[-1]['paragraphs'][0])):
        add(1, '导语重复', paragraphs[0], '上一篇也从日期写起。先写关键变化或有出处的场景，保留日期。')
    if len(paragraphs) > 1:
        parts = [s.strip() for s in re.split('[。！？]', paragraphs[-1]) if len(s.strip()) >= 20]
        if any(s in '\n'.join(paragraphs[:-1]) for s in parts):
            add(len(paragraphs), '末段复述', paragraphs[-1], '收尾重复前文整句，保留有新信息的部分。')
    if evidence is not None and (len(refs) != len(paragraphs) or any(
            not group or any(type(i) is not int or not 1 <= i <= len(evidence) for i in group) for group in refs)):
        add(0, '引用错位', story['title'], '检查每一段对应的证据编号。')
        return found
    names = company_names('\n'.join(row['text'] for row in evidence or []))
    for index, text in enumerate(texts):
        for company in names:
            for conflict in company.get('conflicts', []):
                if re.search(r'(?<![a-zA-Z])' + re.escape(conflict) + r'(?![a-zA-Z])', text, re.I):
                    add(index, '专名拼写', text, f"核对报道主体。该公司的官方拼写为 {company['name']}。")
        # The style pass masks quotations. A name inside quotes must still be legible.
        if HANGUL.search(text) and not any(i['position'] == index and i['label'] == '混写专名' for i in found):
            add(index, '混写专名', text, NAME_NOTE)
        if not evidence:
            continue
        ids = refs[index - 1] if index else sorted({i for group in refs for i in group})
        cited = '\n'.join(evidence[i - 1]['text'] for i in ids)
        for label, note in _facts(mask_non_prose(text), cited):
            if label == '缺少通知' and any(f['position'] == index and f['label'] == '罢工状态' for f in found):
                continue
            add(index, label, text, note)
    return found


def _issue_evidence(rows):
    # Keep the installed, standalone skill usable for plain text. Table IDs
    # must be reconstructed by the exact same code that built the prompt.
    root = Path(__file__).resolve().parents[3]
    if not (root / 'hotrank/press/copydesk.py').is_file():
        if any(row.get('tables') for row in rows):
            raise ValueError('请使用 HotDay 仓库内的校对脚本核对表格引用。')
        return [dict(text=line.strip()) for row in rows
                for line in row['content'][:18000].splitlines() if line.strip()]
    sys.path.insert(0, str(root))
    try:
        from hotrank.press.copydesk import evidence
    finally:
        sys.path.pop(0)
    return evidence(rows)


def review_issue(issue, cards, cutoff):
    by_id = {row['id']: row for row in cards} if cards is not None else None
    if by_id is not None and len(by_id) != len(cards):
        raise ValueError('候选与补充材料的编号重复。')
    previous = []
    for story in issue['articles']:
        material = None
        if by_id is not None:
            material = _issue_evidence([by_id[key] for key in story['packet']])
        for item in review_story(story, material, cutoff, previous):
            yield (story['title'], item['position'], item['label'], item['excerpt'], item['note'])
        previous.append(story)


def review(text, *, cutoff=None):
    """Yield (article, line, category, excerpt, editing question)."""
    article = ""
    # A pasted excerpt from a PDF can contain layout breaks inside Chinese
    # words. Join only explicitly escaped breaks; keep original line numbers.
    lines = mask_non_prose(text).splitlines()
    index = 0
    lead_pending = previous_date = False
    while index < len(lines):
        number = index + 1
        line = lines[index]
        index += 1
        starts = [0]
        while line.endswith("\\") and index < len(lines):
            starts.append(len(line) - 1)
            line = line[:-1] + lines[index]
            index += 1
        if line.startswith("@") and line.count("|") == 5:
            _, _, title, _, _, deck = line.split("|")
            article = title.strip()
            lead_pending = True
            line = title + "。" + deck
        elif line.startswith(("# ", "## ")):
            article = line.lstrip("# ").strip()
            lead_pending = True
        elif lead_pending and line.strip() and not line.startswith("#"):
            this_date = bool(DATE_LEAD.match(line))
            if previous_date and this_date:
                yield article, number, '导语重复', line[:24], '相邻两篇都从日期写起，核对能否从事实写起。'
            previous_date, lead_pending = this_date, False
        if cutoff:
            for label, fragment, note in temporal(line, cutoff):
                yield article, number, label, fragment, note
        if HANGUL.search(line):
            yield article, number, '混写专名', line[:90], NAME_NOTE
        if STRIKE.search(line) and NEG_NOTICE.search(line) and not re.search('宣布延期|宣布推迟|推迟了原定', line):
            yield article, number, '罢工状态', line[:90], '没有通知不等于罢工已延期，核对两者发生的时间。'
        for match in RATE_CHANGE.finditer(line):
            before, after, reported = map(Decimal, match.groups())
            if before != 100 and reported and abs(after - before) == reported:
                row = number + bisect_right(starts, match.start()) - 1
                yield article, row, "变化单位", match.group(), "两项比例之差用百分点表示。若写相对增减幅，核对基数。"
        for pattern, label, note in CHECKS:
            for match in pattern.finditer(line):
                row = number + bisect_right(starts, match.start()) - 1
                yield article, row, label, match.group(), note


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="UTF-8 文稿路径或 -")
    parser.add_argument("--cutoff", type=datetime.fromisoformat, help="截稿时间或日期")
    parser.add_argument("--candidates", type=Path, help="原始候选 JSON，仅配合 issue.json")
    args = parser.parse_args()
    try:
        text = sys.stdin.read() if args.path == "-" else Path(args.path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        parser.error(str(exc))
    if not re.search(r"[\u3400-\u9fff]", mask_non_prose(text)):
        parser.error("没有找到可检查的中文稿件。")
    count = 0
    cutoff = args.cutoff.date() if args.cutoff else None
    structured = args.path.endswith('.json') or args.candidates is not None
    try:
        if structured:
            issue = json.loads(text)
            cards = json.loads(args.candidates.read_text(encoding='utf-8')) if args.candidates else None
            if args.candidates:
                supplements = args.candidates.with_name('supplements.json')
                if supplements.is_file():
                    extras = json.loads(supplements.read_text(encoding='utf-8'))
                    if not isinstance(extras, list) or not isinstance(cards, list):
                        raise ValueError('候选与补充材料必须为数组。')
                    cards.extend(extras)
            results = list(review_issue(issue, cards, cutoff or date.fromisoformat(issue['date'])))
        else:
            results = review(text, cutoff=cutoff)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    for title, number, label, fragment, note in results:
        prefix = f"《{title}》" if title else ""
        location = ("标题" if number == 0 else f"第 {number} 段") if structured else f"第 {number} 行"
        print(f"{prefix}{location}　{label}　“{fragment}”　{note}")
        count += 1
    print(f"有 {count} 处建议复读。仍需核对原始材料和上下文。")


if __name__ == "__main__":
    main()
