"""Deterministic shortlist and running order for a frozen set of press articles."""

import re
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from math import ceil
from unicodedata import normalize
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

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


def _publisher_country(row):
    # hotToday supplies outlet metadata alongside country. Older snapshots also
    # use a bare country code, or a region/country pair, as an editorial tag.
    if "publisher_country" in row:
        return row["publisher_country"]
    if row.get("region") not in REGIONS and any(row.get(k) for k in ("publisher", "language", "source_type")):
        return row.get("country")
    return None


def geography(row) -> tuple[str, str]:
    """Use an event annotation, then headline, then lead. Never use the outlet's address."""
    region, country = row.get("event_region"), row.get("event_country")
    if region not in REGIONS and not (isinstance(country, str) and country in _REGION):
        region, country = row.get("region"), row.get("country")
        if region not in REGIONS and _publisher_country(row) == country:
            country = None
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


def event_keys(record):
    """Match redirects, syndicated copies and the manuscript behind a journal entry."""
    key = event_key(record)
    keys = {key}
    if isinstance(record, dict):
        for field in ("canonical_url", "original_url", "fulltext_url", "journal_url"):
            if address := _url_key(record.get(field)):
                keys.add((address, key[1]))
    return keys


def _instant(value):
    """Only an offset-aware instant may be localized or compared to the cutoff."""
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.utcoffset() is not None:
            return stamp.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def _article_day(row):
    try:
        return date.fromisoformat(row.get("article_date"))
    except (ValueError, TypeError):
        return None


def _brasil_feed_matches(row, feed):
    """Only trust the publisher's feed item for this exact article."""
    url = _url_key(row.get("hot_url"))
    if not url or url[0] != "agenciabrasil.ebc.com.br":
        return False
    record = row.get("source_record")
    if record is not None:
        if not isinstance(record, dict) or _url_key(record.get("hot_url")) != url:
            return False
        if _instant(record.get("feed_published_at")) != feed:
            return False
        if record.get("feed_channel") != "agenciabrasil_news":
            return False
    return row.get("feed_channel") == "agenciabrasil_news"


def resolve_publication(row):
    """Opt in for new input only. Replaying a frozen edition must retain its original clocks."""
    result = dict(row)
    source = row.get("source")
    if source not in ("agenciabrasil", "unnews", "deepmind") or row.get("publication_basis"):
        return result
    feed = _instant(row.get("feed_published_at"))
    if not feed:
        return result
    article = _instant(row.get("article_published_at"))
    if source == "agenciabrasil":
        visible = _instant(row.get("visible_published_at"))
        fetched = _instant(row.get("fetched_at"))
        matched = _brasil_feed_matches(row, feed)
        # The page prints minutes. A conflicting visible value always blocks
        # the metadata-only fallback, even when its offset looks familiar.
        if "visible_published_at" in row:
            if not visible and article == feed:
                return result
            agrees = visible and visible.replace(second=0, microsecond=0) == feed.replace(second=0, microsecond=0)
            use_feed = matched and agrees and (not fetched or feed <= fetched)
            basis = "brasil_visible_feed" if use_feed else "brasil_unverified"
        elif article and article - feed == timedelta(hours=3):
            # On older exports the page was already fetched before its alleged
            # release. Use an observed RSS instant, never a blanket subtraction.
            use_feed = matched and fetched and feed <= fetched < article
            basis = "brasil_feed_before_fetch" if use_feed else "brasil_unverified"
        else:
            return result
        if use_feed:
            result.update(article_published_at=row["feed_published_at"], published_precision="instant")
            if "article_date" in row:
                result["article_date"] = feed.astimezone(ZoneInfo("America/Sao_Paulo")).date().isoformat()
    elif source == "unnews" and feed.time() == time(12):
        # The UN feed's noon placeholder identifies a calendar date. Remove it
        # from the instant fallback used by the writer, screener and age bucket.
        result.pop("feed_published_at")
        result.update(feed_date=feed.date().isoformat(), feed_precision="day")
        if article:
            basis = "unnews_article"
        else:
            basis = "unnews_date"
            result.pop("article_published_at", None)
            result.update(article_date=(_article_day(row) or feed.date()).isoformat(), published_precision="day")
    elif source == "deepmind" and article:
        basis = "deepmind_article"
        result["discovery_published_at"] = row["feed_published_at"]
    else:
        return result
    result["publication_basis"] = basis
    fields = ("article_published_at", "feed_published_at", "visible_published_at",
              "article_date", "published_precision", "fetched_at")
    result["publication_original"] = {k: row[k] for k in fields if k in row}
    return result


def timing(row, cutoff):
    """Keep the article clock authoritative, even when another clock disagrees."""
    if cutoff.utcoffset() is None:
        raise ValueError("cutoff must include a time zone")
    end = cutoff.astimezone(timezone.utc)
    article = _instant(row.get("article_published_at"))
    feed = _instant(row.get("feed_published_at"))
    fetched = _instant(row.get("fetched_at"))
    published = article or feed
    flags = []
    delta = (article - feed).total_seconds() if article and feed else None
    # A feed can legitimately lag a release. Flag hour-scale gaps for review.
    if delta is not None and abs(delta) >= 3600:
        flags.append("article_feed_mismatch")
    if row.get("publication_basis") == "brasil_unverified":
        flags.append("brasil_unverified")
    if fetched and published and published > fetched:
        flags.append("publication_after_fetch")
    if fetched and fetched > end:
        flags.append("fetched_after_cutoff")
    if published:
        hours = (end - published).total_seconds() / 3600
        bucket = ("future" if hours <= 0 else "under_12h" if hours < 12 else
                  "12_to_24h" if hours < 24 else "over_24h")
    else:
        bucket = "date_only" if _article_day(row) else "unknown"

    def local(stamp):
        return stamp.astimezone(cutoff.tzinfo).isoformat() if stamp else None

    info = dict(published_local=local(published), fetched_local=local(fetched),
                age_bucket=bucket, time_flags=flags, article_feed_delta_seconds=delta)
    if row.get("publication_basis") == "deepmind_article":
        info["discovery_local"] = local(feed)
    return info


def age_bucket(row, cutoff):
    return timing(row, cutoff)["age_bucket"]


def _time_reason(row, info):
    bucket = info["age_bucket"]
    basis = row.get("publication_basis")
    if info["published_local"]:
        label = "原文时间" if _instant(row.get("article_published_at")) else "订阅时间"
        if basis in ("brasil_feed_before_fetch", "brasil_visible_feed"):
            label = "订阅时间"
        elif basis == "deepmind_article":
            label = "正式发布时间"
        age = {"under_12h": "不足12小时", "12_to_24h": "12至24小时", "over_24h": "已满24小时"}
        parts = [f"{label}换算至截稿地为 {info['published_local']}", age[bucket]]
    elif bucket == "date_only":
        parts = [f"原站日期 {row['article_date']}（仅日期）"]
    else:
        parts = ["发布日期待核"]
    if basis == "brasil_visible_feed":
        parts.append("网页显示时刻与同条订阅相符")
    elif basis == "brasil_feed_before_fetch":
        parts.append("网页元数据比订阅晚3小时且晚于抓取，按同条订阅计")
    elif basis == "brasil_unverified":
        parts.append("网页与订阅时刻未能交叉确认，待核")
    elif basis in ("unnews_date", "unnews_article"):
        parts.append(f"订阅仅作日期参考 {row['feed_date']}")
    elif basis == "deepmind_article":
        parts.append(f"订阅发现时间 {info['discovery_local']}")
    if info["fetched_local"]:
        parts.append(f"抓取时间 {info['fetched_local']}")
    if "article_feed_mismatch" in info["time_flags"]:
        parts.append(f"原文与订阅时间相差 {info['article_feed_delta_seconds'] / 3600:+g} 小时，待核")
    if "publication_after_fetch" in info["time_flags"]:
        parts.append("发布时间晚于抓取时间，待核")
    return " · ".join(parts)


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


_ROUNDUP = re.compile(
    r"^(?:【|\[)?(?:爱范儿|科技|新闻|每日|今日|周末)?(?:早报|晚报|晨报|日报|周报|早知道|新闻汇总)"
    r"\s*(?:[\]|】:/·丨—-]|$)|"
    r"^(?:daily|weekly|morning|evening|weekend|news|tech|ai)(?: news)? "
    r"(?:round[ -]?up|digest|briefing|headlines|recap|wrap[ -]?up)\b|"
    r"^(?:round[ -]?up|news in brief|the week in review|today['’]s top stories|top headlines)\s*[:|-]",
    re.I)
_HEISE_DAILY = re.compile(r"^(?:Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag)\s*:", re.I)


def is_roundup(row):
    """A digest may mention an event, but cannot represent one standalone story."""
    if row.get("article_kind") in ("digest", "roundup", "newsletter"):
        return True
    for field in ("hot_label", "article_title"):
        title = normalize("NFKC", (row.get(field) or "").strip())
        if _ROUNDUP.search(title) or (row.get("source") == "heise" and _HEISE_DAILY.match(title)):
            return True
        if row.get("source") == "yna" and re.match(r"^kospi (?:200 )?closing price list\b", wire_headline(title)):
            return True
    return False


def _normalized(text):
    return normalize("NFKC", " ".join(text.split())).casefold()


def _candidate(row, cutoff):
    title = _normalized(row.get("hot_label") or "")
    content = (row.get("content") or "").strip()
    body = " ".join(content.split())
    kind = row.get("article_kind", "article")
    if (not row.get("source") or not title or len(body) < 150 or _normalized(body) == title
            or not _url_key(row.get("hot_url")) or kind not in ("article", "abstract") or is_roundup(row)):
        return None
    info = timing(row, cutoff)
    bucket = info["age_bucket"]
    if bucket == "future" or "fetched_after_cutoff" in info["time_flags"]:
        return None
    if info["published_local"]:
        day = datetime.fromisoformat(info["published_local"]).date()
    else:
        day = _article_day(row) or date.min
        # Tomorrow can already have started in the publisher's calendar.
        if day > cutoff.astimezone(timezone(timedelta(hours=14))).date():
            return None
        day = min(day, cutoff.date())

    category, section = classify(row)
    paragraphs = sum(bool(line.strip()) for line in content.splitlines())
    credit = bool(row.get("article_credit"))
    quality = min(paragraphs, 6) + min(len(body) // 500, 4) + int(credit)
    evidence = "仅有摘要，限短讯" if kind == "abstract" else f"正文 {paragraphs} 段"
    reason = " · ".join([_time_reason(row, info), evidence, "有署名" if credit else "署名待核"])
    board_rank = row.get("board_rank")
    if type(board_rank) is int and 1 <= board_rank <= 5:
        quality += 1
        reason += f" · 来源榜单第 {board_rank} 名"
    region, country = geography(row)
    card = dict(row, category=category, section=section, reason=reason, excerpt=content[:250],
                region=region, country=country, **info)
    # From here on region/country are the editable decision, including later
    # continuity adjudications. Do not carry a second, stale event annotation.
    card.pop("event_region", None)
    card.pop("event_country", None)
    if (publisher := _publisher_country(row)) is not None:
        card["publisher_country"] = publisher

    # Compare recent reporting across midnight. Give current date-only releases
    # the same chance as today's news without assigning a publication hour.
    days = (cutoff.date() - day).days
    tier = {"under_12h": 0, "12_to_24h": 1, "over_24h": max(2, days)}.get(bucket, days)
    rank = (tier, kind == "abstract", -quality, -day.toordinal(), row["hot_url"],
            str(row.get("event_key") or ""), title, body)
    return rank, card


def make_card(row, cutoff):
    """Build one eligible card. The caller assigns its ID and checks history and duplicates."""
    candidate = _candidate(row, cutoff)
    return candidate[1] if candidate else None


def prepare(rows, *, cutoff: datetime, previous=(), limit=120) -> list[dict]:
    """Rank the supplied collection window, reserving a quarter for less frequent sources."""
    if cutoff.utcoffset() is None:
        raise ValueError("cutoff must include a time zone")
    if limit < 0:
        raise ValueError("limit must be nonnegative")
    seen_urls = {key for ref in previous for key in event_keys(ref)}
    ranked = []
    for row in rows:
        if not seen_urls.isdisjoint(event_keys(row)):
            continue
        if candidate := _candidate(row, cutoff):
            ranked.append(candidate)

    pool, seen_titles, seen_bodies = [], set(), set()
    ranked.sort(key=lambda item: item[0])
    for card in _latest_wire_versions(card for _, card in ranked):
        keys = event_keys(card)
        event = str(card.get("event_key") or "")
        title = _normalized(card["hot_label"])
        body = _normalized(card["content"])
        # Avoid collapsing unrelated, generically titled releases such as "Daily brief".
        match_title = card["source"] != "yna" and len(title) >= 12 and (title, event) in seen_titles
        if not seen_urls.isdisjoint(keys) or match_title or (body, event) in seen_bodies:
            continue
        seen_urls.update(keys)
        seen_titles.add((title, event))
        seen_bodies.add((body, event))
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


_TECHNICAL_CONFLICT = re.compile(
    r'\b(?:air defen[cs]e system|missile (?:battery|launcher|defen[cs]e)|exploitability|'
    r'exploit development|(?:cyberattack|attack technique|exploit)s? (?:is |are )?(?:targeting|against) '
    r'(?:coding|AI|software) agents?|weapon systems?|combat tactics)\b'
    r'|导弹发射|武器操作|漏洞利用方法', re.I)


def unsuitable(row):
    """Apply the desk's exclusions to rule backfills and supplementary material as well."""
    return is_roundup(row) or bool(_TECHNICAL_CONFLICT.search(
        row.get('hot_label', '') + ' ' + row.get('excerpt', '')[:250]))


def plan(candidates, recommended, *, count=30, reserves=10, classic=False) -> tuple[list[dict], list[dict]]:
    """Validate model IDs, backfill in rule order, and return disjoint main and reserve lists."""
    if count < 0 or reserves < 0:
        raise ValueError("count and reserves must be nonnegative")
    by_id = {}
    for row in candidates:
        if not classic and unsuitable(row):
            continue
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
