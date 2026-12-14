import unittest
from collections import Counter
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo

from hotrank.press.editorial import REGIONS, geography, plan, prepare, wire_headline


CUTOFF = datetime(2026, 12, 13, 18, tzinfo=ZoneInfo("America/Los_Angeles"))


def story(number, **changes):
    return {
        "source": f"paper-{number % 10}",
        "hot_url": f"https://example.org/news/{number}",
        "hot_label": f"Local bulletin number {number}",
        "content": f"Field notes {number}. " + "\n\n".join([
            "City officials measured the traffic through the central station last month.",
            "Passengers reported long waits on their way to the platforms at rush hour.",
            "The council published the findings alongside its plans for the next year.",
        ]),
        "article_credit": "A. Reporter",
        "article_date": "2026-12-13",
        "article_kind": "article",
        **changes,
    }


class PrepareTest(unittest.TestCase):
    def test_wire_revisions_cannot_occupy_reserve_slots(self):
        title = 'Seoul stocks rebound on tech gains'
        rows = [story(i, source='yna', article_published_at=f'2026-12-13T15:0{i}:00+09:00',
                      hot_label=t) for i, t in enumerate(
                      [title, '(LEAD) ' + title, '(2nd LD) ' + title, 'KOSPI 200 Closing Price List-4'])]
        cards = prepare(rows, cutoff=CUTOFF)
        main, reserve = plan(cards, [1, 2, 3, 4], count=2, reserves=2)
        self.assertEqual([a['hot_url'] for a in main + reserve], [rows[2]['hot_url']])

    def test_cross_timezone_and_date_precision(self):
        rows = [
            story(1, article_published_at="2026-12-14T10:59:59+09:00"),
            story(2, article_published_at="2026-12-14T11:00:00+09:00"),
            story(3, article_published_at="2026-12-14T11:09:00+09:00"),
            story(4, article_date="2026-12-14", source="stats_cn"),
            story(5, article_date="2026-12-15"),
            story(6, feed_published_at="2026-12-14T01:00:00Z"),
            story(7, article_date=None, feed_published_at="2026-12-14T02:01:00Z"),
            story(8, article_date=None),
            story(9, article_date="2026-12-12"),
        ]
        selected = prepare(rows, cutoff=CUTOFF)
        self.assertEqual([r["hot_url"] for r in selected], [story(i)["hot_url"] for i in (1, 4, 6, 9, 8)])
        self.assertIn("原站日期 2026-12-14", selected[1]["reason"])
        self.assertNotIn("article_published_at", selected[1])
        self.assertIn("订阅时间", selected[2]["reason"])
        self.assertIn("待核", selected[-1]["reason"])
        with self.assertRaises(ValueError):
            prepare(rows, cutoff=CUTOFF.replace(tzinfo=None))

    def test_fall_back_distinguishes_both_0130s(self):
        cutoff = datetime(2026, 11, 1, 1, 30, tzinfo=CUTOFF.tzinfo, fold=1)
        rows = [
            story(1, article_published_at="2026-11-01T01:45:00-07:00"),
            story(2, article_published_at="2026-11-01T01:45:00-08:00"),
        ]
        self.assertEqual([row["hot_url"] for row in prepare(rows, cutoff=cutoff)], [rows[0]["hot_url"]])

    def test_historical_urls_titles_and_syndicated_text(self):
        past = ["https://EXAMPLE.org/news/1/?utm_source=x#top", "https://arxiv.org/abs/2612.12345v1"]
        rows = [
            story(1),
            story(2, hot_url="https://arxiv.org/abs/2612.12345v2"),
            story(3, hot_url="https://example.org/news/1?id=2"),
            story(4, hot_url="https://example.org/news/1?id=2&fbclid=abc"),
            story(5, hot_label="OPENAI confirms new service"),
            story(6, hot_label="OpenAI    confirms new service"),
            story(7, content=story(5)["content"].replace("\n", " ")),
            story(8, hot_label="OpenAI confirms new earnings"),
        ]
        before = deepcopy(rows)
        cards = prepare(rows, cutoff=CUTOFF, previous=past)
        self.assertEqual(rows, before)
        self.assertEqual(cards, prepare(reversed(rows), cutoff=CUTOFF, previous=past))
        self.assertEqual([r["hot_url"] for r in cards], [rows[i]["hot_url"] for i in (2, 4, 7)])

    def test_multilingual_headlines_and_card_integrity(self):
        samples = [
            ("海外手机芯片产线启用", "tech"), ("半導体の新工場", "tech"),
            ("KI für Roboter", "tech"), ("인공지능과 로봇", "tech"),
            ("AI模型落地", "tech"), ("Investment gains in exports", "business"),
            ("한국의 수출 실적", "business"), ("企业财报公布", "business"),
            ("Chairperson explains the change", "world"), ("신라면 시식", "world"),
        ]
        rows = [story(i, hot_label=title) for i, (title, _) in enumerate(samples)]
        rows[0]["content"] *= 3
        cards = prepare(rows, cutoff=CUTOFF)
        self.assertEqual({r["hot_label"]: r["category"] for r in cards}, dict(samples))
        for row in cards:
            self.assertTrue(row["reason"] and row["section"])
            self.assertTrue(150 <= len(row["excerpt"]) <= 250)
            self.assertIn(row["excerpt"], row["content"])

    def test_no_teasers_or_missing_metadata(self):
        rows = [
            story(1, content="Preview"), story(2, content=None), story(3, source=""),
            story(4, hot_url=""), story(5, hot_label=" "), story(6, article_kind="snippet"),
            story(7, hot_label="title " * 40, content="title " * 40),
        ]
        self.assertEqual(prepare(rows, cutoff=CUTOFF), [])
        self.assertEqual(prepare([story(8)], cutoff=CUTOFF, limit=0), [])

    def test_wide_selection_retains_older_local_sources(self):
        rows = [story(i, hot_label=f"AI research finding {i}") for i in range(180)]
        rows.extend(story(i, article_date="2026-12-01", source=f"local-{i}") for i in range(180, 200))
        cards = prepare(rows, cutoff=CUTOFF)
        self.assertEqual([r["id"] for r in cards], list(range(1, 121)))
        self.assertTrue(any("来源轮选" in r["reason"] and r["source"].startswith("local-") for r in cards))
        self.assertEqual(cards, prepare(reversed(rows), cutoff=CUTOFF))


class PlanTest(unittest.TestCase):
    def test_recommendations_are_validated_and_gaps_filled(self):
        cards = prepare([story(i) for i in range(10)], cutoff=CUTOFF)
        before = deepcopy(cards)
        picks, backup = plan(cards, [True, 0, 77, "4", 5.0, 8, 8, [], 3], count=4, reserves=2)
        self.assertEqual([row["id"] for row in picks], [8, 3, 1, 2])
        self.assertEqual([row["id"] for row in backup], [4, 5])
        self.assertEqual(cards, before)
        self.assertEqual(plan(cards, []), plan(cards, [False, "1", -1, None]))
        self.assertEqual(plan(cards, [], count=0, reserves=0), ([], []))

    def test_fill_a_full_issue_and_balance_sections(self):
        rows = [
            story(i, hot_label=f"{topic} bulletin number {i}")
            for i in range(150) for topic in [("AI", "Inflation", "Library")[i % 3]]
        ]
        cards = prepare(rows, cutoff=CUTOFF)
        tech_only = [r["id"] for r in reversed(cards) if r["category"] == "tech"]
        for priorities in ([], tech_only):
            main, reserve = plan(cards, priorities)
            self.assertEqual((len(main), len(reserve)), (30, 10))
            self.assertEqual(len({row["id"] for row in main + reserve}), 40)
            self.assertEqual(Counter(r["category"] for r in main), {"tech": 17, "business": 9, "world": 4})
            self.assertLessEqual(max(Counter(r["source"] for r in main).values()), 6)
            if priorities:
                self.assertEqual(main[0]["id"], priorities[0])

    def test_source_limit_relaxes_only_when_supply_requires_it(self):
        rows = [story(i, source="crowded" if i < 40 else f"source-{i}") for i in range(90)]
        cards = prepare(rows, cutoff=CUTOFF)
        priorities = [row["id"] for row in cards if row["source"] == "crowded"]
        main, reserve = plan(cards, priorities)
        self.assertEqual(sum(r["source"] == "crowded" for r in main), 6)
        self.assertEqual(sum(r["source"] == "crowded" for r in reserve), 2)
        main, reserve = plan(prepare(rows[:40], cutoff=CUTOFF), [])
        self.assertEqual((len(main), len(reserve)), (30, 10))

    def test_abstracts_only_support_limited_briefs(self):
        rows = [story(i, source="arxiv", article_kind="abstract") for i in range(50)]
        cards = prepare(rows, cutoff=CUTOFF)
        self.assertEqual(len(cards), 12)
        main, reserve = plan(cards, [])
        self.assertEqual((len(main), len(reserve)), (2, 1))
        self.assertTrue(all("仅有摘要" in row["reason"] for row in main + reserve))


class GeographyTest(unittest.TestCase):
    def test_event_location_over_publisher_dateline_and_demonyms(self):
        cases = [
            ("Chinese chipmaker opens office in India", "south_asia", "IN"),
            ("韩国公司在印度尼西亚投资", "southeast_asia", "ID"),
            ("삼성전자, 브라질에서 신제품 출시", "latin_america", "BR"),
            ("AI-Rechenzentrum in Deutschland", "europe", "DE"),
            ("U.S. court ruling on AI", "north_america", "US"),
            ("Seoul and Tokyo open talks", "east_asia", ""),
            ("Japan and Canada sign joint agreement", "global", ""),
            ("Service rolls out in Singapore and India", "global", ""),
            ("New plants in the U.S. and Canada", "north_america", ""),
            ("Latin American telecom", "latin_america", ""),
            ("Research from across the EU", "europe", ""),
            ("Global market outlook", "global", ""),
            ("School closures | Global News", "unknown", ""),
            ("Tell us how the chips work", "unknown", ""),
        ]
        for title, region, country in cases:
            with self.subTest(title=title):
                row = story(1, source="yna", hot_label=title)
                self.assertEqual(geography(row), (region, country))
        row = story(1, source="yna", content="By Kim\n\nSEOUL, Dec. 14 (Yonhap) -- New labs opened in Nairobi.")
        self.assertEqual(geography(row), ("africa", "KE"))
        row["content"] = "SEOUL, Dec. 14 (Yonhap) -- Researchers published their model."
        self.assertEqual(geography(row), ("unknown", ""))

    def test_model_annotations_are_applied_before_balancing(self):
        cards = prepare([story(1, hot_label="South Korean company discusses investment")], cutoff=CUTOFF)
        self.assertEqual(cards[0]["country"], "KR")
        annotated = dict(cards[0], region="oceania", country="NZ")
        main, _ = plan([annotated], [1])
        self.assertEqual((main[0]["region"], main[0]["country"]), ("oceania", "NZ"))
        self.assertEqual(geography(dict(annotated, region="global", country="")), ("global", ""))
        self.assertEqual(geography(dict(annotated, region="middle_east", country="ZZ")), ("middle_east", ""))

    def test_shortlist_interleaves_regions_even_with_many_prominent_east_asian_stories(self):
        countries = ["KR"] * 150 + "BR GB IN SG AE KE NZ US".split() * 10
        rows = [story(i, country=code, board_rank=1 if code == "KR" else 15) for i, code in enumerate(countries)]
        cards = prepare(rows, cutoff=CUTOFF, limit=180)
        self.assertEqual(len(cards), 180)
        self.assertEqual({r["region"] for r in cards[:9]}, set(REGIONS) - {"unknown", "global"})
        self.assertEqual(cards, prepare(reversed(rows), cutoff=CUTOFF, limit=180))

    def test_geo_caps_preserve_sections_and_coverage_when_recommendations_are_skewed(self):
        rows = []
        for i, code in enumerate("KR JP CN US CA BR DE IN SG AE NG AU".split()):
            for j in range(48 if code == "KR" else 12):
                rows.append(dict(id=len(rows) + 1, country=code, source=f"source-{(i + 2*j) % 12}",
                                 category=("tech", "business", "world")[j % 3]))
        main, backup = plan(rows, list(range(1, 45)), count=32, reserves=12)
        self.assertEqual((len(main), len(backup)), (32, 12))
        self.assertEqual({r["region"] for r in main}, set(REGIONS) - {"unknown", "global"})
        self.assertEqual(Counter(r["category"] for r in main), {"tech": 18, "business": 9, "world": 5})
        self.assertEqual(main[0]["id"], 1)
        for selected, regional, national in ((main, 9, 6), (backup, 4, 3)):
            self.assertLessEqual(max(Counter(r["region"] for r in selected).values()), regional)
            for field in ("country", "source"):
                self.assertLessEqual(max(Counter(r[field] for r in selected).values()), national)

    def test_sparse_feed_relaxes_caps_but_cannot_reintroduce_filtered_ids(self):
        cards = prepare([story(i, source="yna", country="KR") for i in range(52)], cutoff=CUTOFF)
        excluded = {1, 3, 8, 22, 23, 32, 36, 50}
        eligible = [r for r in cards if r["id"] not in excluded]
        main, backup = plan(eligible, list(range(1, 53)), count=32, reserves=12)
        self.assertEqual((len(main), len(backup)), (32, 12))
        self.assertEqual({r["id"] for r in main + backup}, set(range(1, 53)) - excluded)

    def test_wire_updates_keep_new_facts_and_different_publication_days(self):
        titles = ["Exports rise 5 percent", "(LEAD) Exports rise 5 percent", "(3rd LD) Exports rise 8 percent",
                  "Exports rise 5 percent"]
        times = ["2026-12-12T23:00:00Z", "2026-12-13T09:30:00+09:00",
                 "2026-12-13T09:35:00+09:00", "2026-12-14T09:35:00+09:00"]
        rows = [story(i, source="yna", hot_label=title, article_published_at=times[i])
                for i, title in enumerate(titles)]
        self.assertEqual(wire_headline("(URGENT) (2nd LD) Exports rise 5 percent"), wire_headline(titles[0]))
        cards = prepare(rows, cutoff=CUTOFF)
        self.assertEqual({r["hot_url"] for r in cards}, {r["hot_url"] for r in rows[1:]})
