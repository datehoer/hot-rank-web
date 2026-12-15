"""Deterministic shortlist and running order for a frozen set of press articles."""

import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from math import ceil
from unicodedata import normalize
from urllib.parse import parse_qsl, urlsplit

# Approximate the trial issue's text budget by story counts until lengths are known.
_SHARES = {"tech": 55, "business": 30, "world": 15}
_STATS = {"stats_cn", "ons", "abs_au", "destatis", "eurostat", "federalreserve", "worldbank",
          "tsmc_ir", "sec_edgar", "bls", "bls_data", "bea", "hkexnews", "meti", "rbi", "mas", "bcb", "uk_cma", "uk_nao"}
_AI = {"openai", "anthropic", "deepmind", "huggingface", "arxiv", "anthropic_engineering",
       "anthropic_research", "deepseek_updates", "qwen", "metr", "mlperf", "ars_ai",
       "google_research", "mistral", "meta_ai", "artificial_analysis"}
_TECH = {"techcrunch", "ieeespectrum", "heise", "ifanr", "ithome", "sspai",
         "techcabal", "disruptafrica", "restofworld", "techeu", "tecnoblog",
         "tomshardware", "nvidia_news", "esa", "science_news", "nature_news", "nature_research"}
_FINANCE = {"bizwatch", "diyicaijing", "wallstreetcn", "36kr"}
_TOPICS = (
    ("business", "经济与商业",
     r"经济|财报|营收|利润|利率|股市|出口|物价|就业|融资|通胀|贸易|경제|매출|수출|물가|금리|실적|経済|決算|"
     r"\b(?:gdp|inflation|economy|economic|exports?|prices?|jobs?|earnings|funding|revenue|trade|"
     r"unemployment|interest rates?|umsatz|wirtschaft|zinsen|preise)\b"),
    ("tech", "人工智能",
     r"人工智能|大模型|智能体|生成式|인공지능|人工知能|(?<![a-z])(?:ai|ki|llms?|gpt|chatgpt|openai|"
     r"anthropic|claude|gemini|deepseek|artificial intelligence|machine learning)(?![a-z])"),
    ("tech", "科技与工程",
     r"科技|芯片|半导体|机器人|手机|软件|量子|반도체|로봇|半導体|ロボット|"
     r"\b(?:tech|software|chips?|semiconductors?|robots?|robotics|quantum|hardware|satellites?|"
     r"smartphones?|android|iphone|linux|prozessoren|roboter|halbleiter)\b"),
    ("world", "国际与生活",
     r"总统|总理|大选|文化|电影|美食|试吃|대통령|선거|선수|라면|"
     r"\b(?:elections?|president|prime minister|museum|library|food|noodles|film|culture|sports?)\b"),
)


# The event's geography comes from the selection annotations or the article itself.
# These are editorial groupings. In particular, Mexico is in Latin America.
_COUNTRIES = {
    "north_america": "US CA GL BM PM",
    "latin_america": "AR BO BR CL CO CR CU DO EC SV GT HT HN JM MX NI PA PY PE PR UY VE "
                     "AG AI AW BB BL BQ BS BZ CW DM FK GD GF GP GY KN KY LC MF MQ MS SR SX TC TT VC VG VI",
    "europe": "AD AL AT AX BA BE BG BY CH CY CZ DE DK EE ES FI FO FR GB GG GI GR HR HU IE IM IS IT "
              "JE LI LT LU LV MC MD ME MK MT NL NO PL PT RO RS RU SE SI SJ SK SM UA VA",
    "east_asia": "CN HK JP KP KR MN MO TW",
    "south_asia": "AF BD BT IN LK MV NP PK",
    "southeast_asia": "BN ID KH LA MM MY PH SG TH TL VN",
    "middle_east": "AE AM AZ BH GE IL IQ IR JO KW LB OM PS QA SA SY TR YE",
    "africa": "AO BF BI BJ BW CD CF CG CI CM CV DJ DZ EG EH ER ET GA GH GM GN GQ GW KE KM LR LS LY "
              "MA MG ML MR MU MW MZ NA NE NG RE RW SC SD SH SL SN SO SS ST SZ TD TG TN TZ UG YT ZA ZM ZW",
    "oceania": "AS AU CC CK CX FJ FM GU KI MH MP NC NF NR NU NZ PF PG PN PW SB TK TO TV VU WF WS",
    # Keep valid country IDs even where the trial has no matching regional desk.
    "unknown": "AQ BV GS HM IO KG KZ TF TJ TM UM UZ",
}
_REGION = {code: region for region, codes in _COUNTRIES.items() for code in codes.split()}
REGIONS = (*_COUNTRIES, "global")


# Prefer explicit places over inferences from brands, languages, domains or publishers.
# The short list is intentionally conservative. Ambiguous company names are omitted.
_PLACES = {
    "US": r"美国|美國|미국|\b(?:United States|American|California|New York|Washington DC|Texas|"
          r"Silicon Valley|San Francisco|Federal Reserve|(?-i:USA|US))\b|\bU\.S\.(?![a-z])",
    "CA": r"加拿大|캐나다|\b(?:Canad(?:a|ian)|Ottawa|Toronto|Vancouver|Ontario|Quebec)\b",
    "BR": r"巴西|브라질|\b(?:Bra[zs]il(?:ian)?|São Paulo|Rio de Janeiro)\b",
    "MX": r"墨西哥|\bMexic(?:o|an)\b",
    "AR": r"阿根廷|\b(?:Argentina|Buenos Aires)\b",
    "CL": r"智利|\bChile\b", "CO": r"哥伦比亚|\bColombia\b", "PE": r"秘鲁|\bPeru\b",
    "GB": r"英国|英國|伦敦|영국|\b(?:Britain|British|United Kingdom|England|London|UK)\b|\bU\.K\.",
    "DE": r"德国|德國|柏林|독일|\b(?:Germany|German|Berlin|Deutschland|München)\b",
    "FR": r"法国|法國|巴黎|프랑스|\b(?:France|French|Paris|Frankreich)\b",
    "IT": r"意大利|\b(?:Italy|Italian|Rome)\b", "ES": r"西班牙|\b(?:Spain|Madrid)\b",
    "CH": r"瑞士|\b(?:Switzerland|Swiss|Zurich|Geneva)\b", "NL": r"荷兰|\b(?:Netherlands|Dutch|Amsterdam)\b",
    "PL": r"波兰|\b(?:Poland|Warsaw)\b", "UA": r"乌克兰|\b(?:Ukrain(?:e|ian)|Kyiv)\b",
    "RU": r"俄罗斯|\b(?:Russia(?:n)?|Moscow)\b", "IE": r"爱尔兰|\b(?:Ireland|Dublin)\b",
    "CN": r"中国|中國|北京|上海|深圳|중국|\b(?:China|Chinese|Beijing|Shanghai|Shenzhen)\b",
    "JP": r"日本|东京|東京|일본|\b(?:Japan(?:ese)?|Tokyo|Osaka)\b",
    "KP": r"朝鲜|北韩|平壤|북한|\b(?:(?:N\.|North) Korea[n]?|Pyongyang)\b",
    "KR": r"韩国|韓國|首尔|한국|서울|\b(?:(?:S\.|South) Korea[n]?|Seoul|Busan|KOSPI)\b",
    "TW": r"台湾|臺灣|台北|\b(?:Taiwan(?:ese)?|Taipei)\b", "HK": r"香港|\bHong Kong\b",
    "ID": r"印度尼西亚|印尼|雅加达|\b(?:Indonesia[n]?|Jakarta)\b",
    "IN": r"印度|인도(?!네시아)|\b(?:India[n]?|Delhi|Mumbai|Bengaluru)\b",
    "PK": r"巴基斯坦|\bPakistan\b", "BD": r"孟加拉国|\bBangladesh\b",
    "SG": r"新加坡|\bSingapore\b", "VN": r"越南|\b(?:Viet ?nam|Hanoi)\b",
    "MY": r"马来西亚|\bMalaysia\b", "TH": r"泰国|\b(?:Thailand|Bangkok)\b",
    "PH": r"菲律宾|\b(?:Philippines|Manila)\b",
    "AE": r"阿联酋|迪拜|\b(?:UAE|United Arab Emirates|Dubai|Abu Dhabi)\b",
    "SA": r"沙特|\b(?:Saudi Arabia|Riyadh)\b", "IL": r"以色列|\b(?:Israel|Tel Aviv)\b",
    "IR": r"伊朗|\b(?:Iran|Tehran)\b", "TR": r"土耳其|\b(?:Turkey|Türkiye|Istanbul)\b",
    "PS": r"巴勒斯坦|加沙|\b(?:Palestine|Gaza)\b",
    "EG": r"埃及|\b(?:Egypt|Cairo)\b", "ZA": r"南非|\b(?:South African?|Cape Town|Johannesburg)\b",
    "KE": r"肯尼亚|\b(?:Kenya|Nairobi)\b", "NG": r"尼日利亚|\b(?:Nigeria|Lagos)\b",
    "GH": r"加纳|\bGhana\b", "ET": r"埃塞俄比亚|\bEthiopia\b",
    "AU": r"澳大利亚|澳洲|悉尼|호주|\b(?:Australia[n]?|Sydney|Melbourne|Canberra)\b",
    "NZ": r"新西兰|\b(?:New Zealand|Auckland)\b",
    "europe": r"欧洲|欧盟|欧元区|유럽|\b(?:Europe(?:an)?|EU|Eurozone|Europa)\b",
    "africa": r"非洲|\bAfrica[n]?\b", "north_america": r"北美|\bNorth American?\b",
    "latin_america": r"拉丁美洲|拉美|南美洲|\b(?:Latin|South) American?\b",
    "middle_east": r"中东|\bMiddle East\b", "oceania": r"大洋洲|\bOceania\b",
    "southeast_asia": r"东南亚|东盟|\b(?:South[ -]?east Asia|ASEAN)\b",
    "south_asia": r"南亚|\bSouth Asia\b", "east_asia": r"东亚|\bEast Asia\b",
    "global": r"全球|全世界|세계|\b(?:worldwide|global(?! news)|around the world)\b",
}
_PLACE = re.compile("|".join(f"(?P<{name}>{expr})" for name, expr in _PLACES.items()), re.I)
_LOCATION = re.compile(r"(?:\b(?:in|across|throughout|near) (?:the )?|位于|在|落地|赴|进驻|迁至)$", re.I)
_JOIN = re.compile(r"\s*(?:,?\s*(?:and|or) (?:the )?|[,、&和与及])\s*", re.I)
_DATELINE = re.compile(r"^(?:By [^\n]+\n+)?[^\n]{0,70}\((?:Yonhap|Reuters|AP)\)\s*[-–—]+\s*", re.I)


def geography(row) -> tuple[str, str]:
    """Use an event annotation, then headline, then lead. Never use the outlet's address."""
    region, country = row.get("region"), row.get("country")
    if region == "global":
        return "global", ""
    if isinstance(country, str) and country in _REGION:
        return _REGION[country], country
    if region in REGIONS:
        return region, ""
    lead = _DATELINE.sub("", (row.get("content") or row.get("excerpt") or "").strip()[:600])
    for text in (row.get("hot_label") or "", lead[:350]):
        matches = list(_PLACE.finditer(normalize("NFKC", text)))
        if not matches:
            continue
        locations = []
        for match in matches:
            prefix = match.string[:match.start()]
            if (_LOCATION.search(prefix) or match.string[match.end():].startswith("에서")
                    or (locations and _JOIN.fullmatch(prefix[locations[-1].end():]))):
                locations.append(match)
        places = {m.lastgroup for m in (locations or matches)}
        countries = places & _REGION.keys()
        regions = {_REGION.get(p, p) for p in places} - {"global"}
        if len(regions) != 1:
            return "global", ""
        return regions.pop(), countries.pop() if len(countries) == 1 else ""
    return "unknown", ""


_FINANCIAL = re.compile(
    r"\b(?:banks?|banking|lenders?|deposits?|receivership|insurers?|payroll|salar(?:y|ies)|"
    r"interest income|payment fraud|lending|asset managers?|stock exchanges?|stock indices|"
    r"fonds|kreditinstitut|bancos?|salários?|juros)\b|银行|銀行|存款|放贷|薪酬|工资|股指|A股|"
    r"은행|예금|금융|給与|保険", re.I)
_FINANCIAL_ACTION = re.compile(
    r"\b(?:frauds?|transactions?|receivership|insur\w*|money|salary|salaries|loans?|"
    r"profits?|payroll|wages?|deposits?|mortgages?|opening accounts?|customer[s]?|"
    r"earn|accounts?|credit|financ\w*|liquidity|transfers?)\b|转账|支付|贷款|工资|薪酬|"
    r"利息|利率|存款|理赔|接管|诈骗|股指|A股|금리|수익|예금", re.I)
_MARKET = re.compile(
    r"\b(?:mergers?|acquisition|takeover|buyout|antitrust|competition authority|"
    r"competition regulator|fundraising|market share|wholesale prices?|investments?|"
    r"export markets?|remittances?|supply chains?|tariffs?|salaries|recruitment|talent|"
    r"supply agreements?|rival bid|(?:raises?|secures?) [$£€]\d)\b|并购|收购|上市募资|"
    r"供应链|招聘|求职|出口市场|关税|매각|인수합병|투자유치", re.I)
_HEALTH = re.compile(r"\b(?:occupational cancers?|infectious diseases?|epidemic|mortality rate|"
                     r"outbreak of|public health)\b|职业癌症|传染病|公共卫生|疾病暴发", re.I)
_AI_DETAIL = re.compile(r"\b(?:chatbots?|generative ai|ai (?:mode|models?|assistants?)|"
                        r"inteligência artificial|modelos? de ia|ia generativa|llm[s]?)\b|"
                        r"\brestringe ia\b|人工智能|大语言模型|生成式模型|推理模型", re.I)


def classify(row):
    """Classify the event before using a publisher/channel as a last resort."""
    source = row["source"]
    title = normalize("NFKC", row["hot_label"]).casefold()
    channel = row.get("feed_channel") or ""
    lead = normalize("NFKC", (row.get("content") or row.get("excerpt") or "")[:540]).casefold()
    context = title + " " + lead
    if _HEALTH.search(title):
        return "world", "健康与社会"
    if _FINANCIAL.search(title) and _FINANCIAL_ACTION.search(context):
        return "business", "金融与市场"
    if _MARKET.search(title) or (_MARKET.search(lead) and re.search(
            r"\b(?:rival|deal|business|fintech|seafood|startup|owners|blocked|supply)\b", title)):
        return "business", "经济与商业"
    if source in _STATS:
        return "business", "经济与数据"
    if _AI_DETAIL.search(title) or source in _AI - {"arxiv"}:
        return "tech", "人工智能"
    for category, section, pattern in _TOPICS:
        if re.search(pattern, title):
            return category, section
    if _FINANCIAL.search(lead) and _FINANCIAL_ACTION.search(lead):
        return "business", "金融与市场"
    if _AI_DETAIL.search(lead):
        return "tech", "人工智能"
    if _HEALTH.search(lead):
        return "world", "健康与社会"
    if _MARKET.search(lead):
        return "business", "经济与商业"
    if source == "arxiv":
        return "tech", "科学研究"
    if source in _TECH or channel.endswith(("_technology", "_science")):
        return "tech", "科技与工程"
    if source in _FINANCE or channel.endswith("_business"):
        return "business", "经济与商业"
    return "world", "环球观察"


def _url_key(url):
    """Ignore fragments and known tracking tags, preserving article identifiers."""
    try:
        parts = urlsplit(url.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return None
        port = parts.port
    except (AttributeError, ValueError):
        return None
    query = tuple(
        (key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in ("gclid", "fbclid")
    )
    path = parts.path.rstrip("/")
    if parts.hostname == "arxiv.org":
        path = re.sub(r"^(/abs/\d{4}\.\d{4,5})v\d+$", r"\1", path)
    return parts.hostname, port if port not in (80, 443) else None, path, query


def event_key(record):
    """Canonical URL plus an explicit event ID, also for references in published issues."""
    if isinstance(record, dict):
        url = record.get("hot_url") or record.get("url")
        event = record.get("event_key")
    elif isinstance(record, (tuple, list)) and len(record) == 2:
        url, event = record
    else:
        url, event = record, None
    return _url_key(url), str(event or "")


def age_bucket(row, cutoff):
    """Do not give a date-only source an invented midnight publication time."""
    for field in ('article_published_at', 'feed_published_at'):
        try:
            stamp = datetime.fromisoformat(row.get(field))
        except (TypeError, ValueError):
            continue
        if stamp.utcoffset() is not None:
            hours = (cutoff.astimezone(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds() / 3600
            return 'under_12h' if hours < 12 else '12_to_24h' if hours < 24 else 'over_24h'
    return 'date_only' if row.get('article_date') else 'unknown'


def _publication(row, cutoff):
    """Return local day and a precision label, or None for future material."""
    for field, label in (("article_published_at", "原文时间"), ("feed_published_at", "订阅时间")):
        if not row.get(field):
            continue
        try:
            stamp = datetime.fromisoformat(row[field])
        except (ValueError, TypeError):
            continue
        if stamp.utcoffset() is not None:
            if stamp.astimezone(timezone.utc) >= cutoff.astimezone(timezone.utc):
                return None
            day = stamp.astimezone(cutoff.tzinfo).date()
            return day, f"{label}换算至截稿地为 {day}"
    try:
        day = date.fromisoformat(row.get("article_date"))
    except (ValueError, TypeError):
        return date.min, "发布日期待核"
    # A date-only article already in this snapshot may be from tomorrow in Asia.
    if day > cutoff.astimezone(timezone(timedelta(hours=14))).date():
        return None
    return min(day, cutoff.date()), f"原站日期 {day}"


def _targets(size):
    if size < len(_SHARES):
        return {}
    targets = {key: size * share // 100 for key, share in _SHARES.items()}
    order = sorted(_SHARES, key=lambda key: size * _SHARES[key] % 100, reverse=True)
    for key in order[:size - sum(targets.values())]:
        targets[key] += 1
    if not targets["world"]:
        targets["tech"] -= 1
        targets["world"] += 1
    return targets


def _rotate(ordered, chosen, *, source_floor=0):
    """Give scarce sources a first look, then rotate regions, publishers, and rank."""
    regions = Counter(row["region"] for row in chosen.values())
    sources = Counter(row["source"] for row in chosen.values())
    remaining = [row for row in ordered if row["id"] not in chosen]
    while remaining:
        index = min(range(len(remaining)), key=lambda i: (
            min(sources[remaining[i]["source"]], source_floor),
            regions[remaining[i]["region"]], sources[remaining[i]["source"]]))
        row = remaining.pop(index)
        yield row
        regions[row["region"]] += 1
        sources[row["source"]] += 1


def _cap(ordered, field, size, share):
    """Find the smallest workable cap when most material comes from very few places."""
    counts = Counter(row[field] for row in ordered)
    required = min(size, len(ordered)) - counts.pop("", 0)
    cap = ceil(size * share / 100)
    while sum(min(n, cap) for n in counts.values()) < required:
        cap += 1
    return cap


def _pick(ordered, size, abstract_limit):
    """Keep recommendation order within the feasible selection, including rule backfills."""
    if not size or not ordered:
        return []
    targets = _targets(size)
    caps = {key: _cap(ordered, key, size, share)
            for key, share in (("region", 28), ("country", 18), ("source", 18))}
    counts = {key: Counter() for key in caps}
    categories, chosen = Counter(), {}

    def take(row, *, quotas=True, limits=caps):
        nonlocal abstract_limit
        if row["id"] in chosen or len(chosen) >= size:
            return
        if quotas and targets and categories[row["category"]] >= targets[row["category"]]:
            return
        if any(row[k] and counts[k][row[k]] >= caps[k] for k in limits):
            return
        if row.get("article_kind") == "abstract":
            if not abstract_limit:
                return
            abstract_limit -= 1
        chosen[row["id"]] = row
        for key in caps:
            counts[key][row[key]] += 1
        categories[row["category"]] += 1

    # Protect the first choice. Give distinct, identifiable regions a chance even
    # when a single news cycle dominates the rankings. Unknown is not a region.
    take(ordered[0])
    represented = set(counts["region"]) - {"unknown", "global"}
    for row in ordered:
        if len(represented) >= size // 3:
            break
        region = row["region"]
        if region not in ("unknown", "global") and region not in represented:
            take(row)
            if row["id"] in chosen:
                represented.add(region)
    for quotas in (True, False):
        for row in ordered:
            if len(chosen) >= size:
                break
            take(row, quotas=quotas)
    # Intersecting caps can still leave vacancies, e.g. one wire supplies a region.
    for limits in (("region", "source"), ("source",), ()):
        if len(chosen) >= size:
            break
        for row in _rotate(ordered, chosen):
            if len(chosen) >= size:
                break
            take(row, quotas=False, limits=limits)
    return [row for row in ordered if row["id"] in chosen]


def _spread(rows):
    """Interleave regions before assigning IDs without changing their internal order."""
    occurrences = Counter()
    slots = []
    for row in rows:
        region = row["region"]
        slots.append((occurrences[region], row))
        occurrences[region] += 1
    return [row for _, row in sorted(slots, key=lambda pair: pair[0])]


def prepare(rows, *, cutoff: datetime, previous=(), limit=120) -> list[dict]:
    """Rank the supplied collection window, reserving a quarter for less frequent sources."""
    if cutoff.utcoffset() is None:
        raise ValueError("cutoff must include a time zone")
    if limit < 0:
        raise ValueError("limit must be nonnegative")
    seen_urls = {event_key(ref) for ref in previous}
    ranked = []
    for row in rows:
        key = event_key(row)
        source = row.get("source")
        title = normalize("NFKC", " ".join((row.get("hot_label") or "").split())).casefold()
        content = (row.get("content") or "").strip()
        body = " ".join(content.split())
        kind = row.get("article_kind", "article")
        if (not key[0] or key in seen_urls or not source or not title or len(body) < 150
                or body.casefold() == title or kind not in ("article", "abstract")):
            continue
        publication = _publication(row, cutoff)
        if not publication:
            continue
        day, timing = publication
        category, section = classify(row)
        paragraphs = sum(bool(line.strip()) for line in content.splitlines())
        credit = bool(row.get("article_credit"))
        quality = min(paragraphs, 6) + min(len(body) // 500, 4) + int(credit)
        evidence = "仅有摘要，限短讯" if kind == "abstract" else f"正文 {paragraphs} 段"
        reason = " · ".join([timing, evidence, "有署名" if credit else "署名待核"])
        board_rank = row.get("board_rank")
        if type(board_rank) is int and 1 <= board_rank <= 5:
            quality += 1
            reason += f" · 来源榜单第 {board_rank} 名"
        region, country = geography(row)
        card = dict(row, category=category, section=section, reason=reason, excerpt=content[:250],
                    region=region, country=country)
        rank = (-day.toordinal(), kind == "abstract", -quality, row["hot_url"], key[1], title, body)
        ranked.append((rank, card))

    pool, seen_titles, seen_bodies = [], set(), set()
    ranked.sort(key=lambda item: item[0])
    for card in _latest_wire_versions(card for _, card in ranked):
        key = event_key(card)
        title = normalize("NFKC", " ".join(card["hot_label"].split())).casefold()
        body = " ".join(card["content"].split())
        # Avoid collapsing unrelated, generically titled releases such as "Daily brief".
        match_title = card["source"] != "yna" and len(title) >= 12 and (title, key[1]) in seen_titles
        if key in seen_urls or match_title or (body, key[1]) in seen_bodies:
            continue
        seen_urls.add(key)
        seen_titles.add((title, key[1]))
        seen_bodies.add((body, key[1]))
        pool.append(dict(card, id=len(pool) + 1))

    max_abstracts = ceil(limit / 10)
    selected = _spread(_pick(pool, ceil(limit * 3 / 4), max_abstracts))
    abstracts = sum(row.get("article_kind") == "abstract" for row in selected)
    # Only the last quarter of the candidate pool gets this preference. Never
    # reserve a published slot or sidestep the date, URL or abstract checks.
    for row in _rotate(pool, {row["id"]: row for row in selected}, source_floor=ceil(limit / 60)):
        if len(selected) >= limit:
            break
        if row.get("article_kind") == "abstract":
            if abstracts >= max_abstracts:
                continue
            abstracts += 1
        selected.append(dict(row, reason=row["reason"] + " · 地区与来源轮选"))
    return [dict(row, id=index) for index, row in enumerate(selected, 1)]


def wire_headline(title: str) -> str:
    """Strip wire edition markers only. Preserve figures, action words and update details."""
    text = normalize("NFKC", " ".join(title.split())).casefold()
    return re.sub(r"^(?:\((?:\d+(?:st|nd|rd|th) ld|lead|urgent|update \d+)\) *)+", "", text)


def _latest_wire_versions(ordered):
    """Collapse same-day wire updates without renumbering a frozen candidate pool."""
    chosen, revisions = [], {}
    for row in ordered:
        if row["source"] == "yna":
            title = wire_headline(row.get("hot_label", ""))
            if re.match(r"^kospi (?:200 )?closing price list\b", title):
                continue
            try:
                stamp = datetime.fromisoformat(row.get("article_published_at"))
            except (TypeError, ValueError):
                stamp = None
            if title and stamp and stamp.utcoffset() is not None:
                key = (stamp.astimezone(timezone(timedelta(hours=9))).date(), title)
                if key in revisions:
                    pos, latest = revisions[key]
                    if stamp > latest:
                        chosen[pos] = row
                        revisions[key] = (pos, stamp)
                    continue
                revisions[key] = (len(chosen), stamp)
        chosen.append(row)
    return chosen


def plan(candidates, recommended, *, count=30, reserves=10) -> tuple[list[dict], list[dict]]:
    """Validate model IDs, backfill in rule order, and return disjoint main and reserve lists."""
    if count < 0 or reserves < 0:
        raise ValueError("count and reserves must be nonnegative")
    by_id = {}
    for row in candidates:
        region, country = geography(row)
        by_id[row["id"]] = dict(row, region=region, country=country)
    ordered = []
    for item in recommended or ():
        if len(ordered) >= count + reserves:
            break
        if type(item) is int and item in by_id:
            ordered.append(by_id.pop(item))
    # Keep the desk's shortlist first. For rule backfills prefer events with
    # confirmed additional reporting over single-source items in the same slot.
    ordered.extend(sorted(by_id.values(), key=lambda row: not row.get("support_titles")))
    ordered = _latest_wire_versions(ordered)
    main = _pick(ordered, count, 2)
    used = {row["id"] for row in main}
    backup = _pick([row for row in ordered if row["id"] not in used], reserves, 1)
    return main, backup
