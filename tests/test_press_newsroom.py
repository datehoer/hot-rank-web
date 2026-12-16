import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from hotrank.press import continuity, editorial


CUTOFF = datetime(2026, 12, 16, 8, tzinfo=ZoneInfo("America/Los_Angeles"))


def article(i=1, **fields):
    return dict(source="heise", publisher="Heise", language="de", country="DE",
                hot_label=f"Local network expansion project {i}",
                hot_url=f"https://paper.example/news/{i}",
                content=f"Report {i}. " + "A new network is due to open this winter. " * 5) | fields


class NewsroomTest(unittest.TestCase):
    def test_journal_and_preprint_versions_share_a_story(self):
        journal = article(fulltext_url="https://arxiv.org/abs/2612.12345v2")
        preprint = "https://arxiv.org/abs/2612.12345v1"
        self.assertEqual(editorial.prepare([journal], cutoff=CUTOFF, previous=[preprint]), [])
        self.assertIn(editorial.event_key(journal), editorial.event_keys(
            dict(url=preprint, journal_url=journal["hot_url"])))
        other = article(2, hot_url=preprint, content="Additional details. " * 20)
        self.assertEqual(len(editorial.prepare([journal, other], cutoff=CUTOFF)), 1)

    def test_outlet_country_stays_with_publisher(self):
        cases = [
            (article(hot_label="Meta Platforms verhindert Überprüfung von Werbung: Millionenstrafe in Frankreich"),
             "europe", "FR"),
            (article(source="techcabal", country="NG", publisher="TechCabal", language="en",
                     hot_label="South Africa’s AI policy ambitions face a funding question"), "africa", "ZA"),
            (article(), "unknown", ""),
            (article(event_country="CA", hot_label="Agreement signed in Berlin"), "north_america", "CA"),
            (article(event_region="global", hot_label="Agreement signed in Berlin"), "global", ""),
        ]
        for row, region, country in cases:
            with self.subTest(row=row["hot_label"]):
                card = editorial.make_card(row, CUTOFF)
                self.assertEqual((card["region"], card["country"]), (region, country))
                self.assertEqual(editorial.geography(card), (region, country))
                self.assertEqual(card["publisher_country"], row["country"])
                self.assertEqual(card["publisher"], row["publisher"])
        self.assertEqual(editorial.geography({"country": "BR"}), ("latin_america", "BR"))

    def test_continuity_can_override_an_earlier_event_annotation(self):
        cards = editorial.prepare([article(event_country="CA")], cutoff=CUTOFF)
        answer = dict(id=1, decision="new", previous="", proof="", reason="", region="africa", country="KE")
        kept, _ = continuity.adjudicate(cards, [], dict(items=[answer]))
        [selected], _ = editorial.plan(kept, [1], count=1)
        self.assertEqual(editorial.geography(selected), ("africa", "KE"))
        self.assertEqual(selected["publisher_country"], "DE")
        self.assertEqual(editorial.geography(article(region="oceania", country="NZ")), ("oceania", "NZ"))

    def test_digest_never_becomes_a_lead_or_reserve(self):
        rows = [
            article(1, hot_label="Mittwoch: Millionenstrafe für Meta Platforms, Mac mini aus texanischer Fertigung"),
            article(2, source="ifanr", hot_label="早报｜新品上市、芯片涨价"),
            article(3, article_title="Weekly news roundup: regulation, technology, investment"),
            article(4, article_kind="digest"),
        ]
        for row in rows:
            self.assertIsNone(editorial.make_card(row, CUTOFF))
        self.assertFalse(editorial.prepare(rows, cutoff=CUTOFF))
        frozen = [dict(row, id=i, category="tech") for i, row in enumerate(rows)]
        self.assertEqual(editorial.plan(frozen, [1, 2, 3]), ([], []))
        main, _ = editorial.plan(frozen, [1, 2, 3], classic=True)
        self.assertEqual([card["id"] for card in main], [1, 2, 3, 0])
        self.assertFalse(editorial.is_roundup(article(hot_label="Am Mittwoch: Neue Brücke eröffnet")))
        self.assertFalse(editorial.is_roundup(article(hot_label="早报社大楼改建成博物馆")))

    def test_conflicting_clocks_are_visible_and_never_corrected(self):
        row = article(source="agenciabrasil", country="BR", article_published_at="2026-12-16T14:30:00Z",
                      feed_published_at="2026-12-16T08:30:00-03:00", fetched_at="2026-12-16T11:36:00Z")
        card = editorial.make_card(row, CUTOFF)
        self.assertEqual(card["article_published_at"], row["article_published_at"])
        self.assertEqual(card["age_bucket"], "under_12h")
        self.assertEqual(card["published_local"], "2026-12-16T06:30:00-08:00")
        self.assertEqual(card["fetched_local"], "2026-12-16T03:36:00-08:00")
        self.assertEqual(card["article_feed_delta_seconds"], 10800)
        self.assertEqual(set(card["time_flags"]), {"article_feed_mismatch", "publication_after_fetch"})
        for detail in ("06:30", "03:36", "+3", "待核"):
            self.assertIn(detail, card["reason"])
        at_cutoff = row | dict(article_published_at=CUTOFF.isoformat())
        self.assertEqual(editorial.timing(at_cutoff, CUTOFF)["age_bucket"], "future")
        self.assertIsNone(editorial.make_card(at_cutoff, CUTOFF))

    def test_visible_time_and_same_item_feed_agree_even_after_metadata_time(self):
        row = article(source="agenciabrasil", feed_channel="agenciabrasil_news",
                      hot_url="https://agenciabrasil.ebc.com.br/economia/noticia/2026-12/sample",
                      article_published_at="2026-12-16T01:20:00-03:00", article_date="2026-12-16",
                      visible_published_at="2026-12-15T22:20-03:00",
                      feed_published_at="2026-12-16T01:20:00Z", fetched_at="2026-12-16T07:00:00Z")
        row["source_record"] = {key: row[key] for key in ("hot_url", "feed_channel", "feed_published_at")}
        new = editorial.resolve_publication(row)
        self.assertEqual(new["publication_basis"], "brasil_visible_feed")
        self.assertEqual(new["article_published_at"], row["feed_published_at"])
        self.assertEqual(new["article_date"], "2026-12-15")
        self.assertEqual(new["publication_original"]["article_published_at"], row["article_published_at"])
        self.assertEqual(editorial.resolve_publication(new), new)
        self.assertEqual(editorial.age_bucket(row, CUTOFF), "under_12h")
        self.assertEqual(editorial.age_bucket(new, CUTOFF), "12_to_24h")
        self.assertIn("网页显示时刻", editorial.make_card(new, CUTOFF)["reason"])

    def test_brasil_old_feed_needs_positive_evidence_and_no_visible_conflict(self):
        row = article(source="agenciabrasil", feed_channel="agenciabrasil_news",
                      hot_url="https://agenciabrasil.ebc.com.br/economia/noticia/2026-12/sample",
                      article_published_at="2026-12-15T20:07:00-03:00",
                      feed_published_at="2026-12-15T17:07:00-03:00", fetched_at="2026-12-15T21:30:22Z")
        record = {key: row[key] for key in ("hot_url", "feed_channel", "feed_published_at")}
        row["source_record"] = record
        new = editorial.resolve_publication(row)
        self.assertEqual(new["publication_basis"], "brasil_feed_before_fetch")
        self.assertEqual(new["article_published_at"], row["feed_published_at"])
        self.assertEqual(editorial.timing(new, CUTOFF)["time_flags"], [])
        self.assertEqual(row["article_published_at"], "2026-12-15T20:07:00-03:00")
        for change in [dict(visible_published_at="2026-12-15T17:20:00-03:00"),
                       dict(visible_published_at=None),
                       dict(fetched_at=None), dict(fetched_at="2026-12-15T20:06Z"),
                       dict(fetched_at="2026-12-15T23:07Z"), dict(source="other"),
                       dict(source_record=dict(record, hot_url=row["hot_url"] + "-other")),
                       dict(source_record=dict(record, feed_published_at="2026-12-15T19:40Z")),
                       dict(article_published_at="2026-12-15T20:07:01-03:00")]:
            with self.subTest(change=change):
                raw = row | change
                kept = editorial.resolve_publication(raw)
                self.assertEqual(kept["article_published_at"], raw["article_published_at"])
                self.assertIn("article_feed_mismatch", editorial.timing(kept, CUTOFF)["time_flags"])

    def test_un_news_noon_is_a_date_and_never_supersedes_the_page(self):
        row = article(source="unnews", feed_published_at="2026-12-15T07:00:00-05:00",
                      published_precision="instant")
        only_day = editorial.resolve_publication(row)
        self.assertEqual(only_day["article_date"], "2026-12-15")
        self.assertEqual(only_day["published_precision"], "day")
        self.assertNotIn("feed_published_at", only_day)
        self.assertEqual(only_day["publication_original"]["feed_published_at"], row["feed_published_at"])
        self.assertEqual(editorial.age_bucket(only_day, CUTOFF), "date_only")
        self.assertIsNone(editorial.make_card(only_day, CUTOFF)["published_local"])
        page = dict(row, article_published_at="2026-12-15T16:35:49-05:00")
        new = editorial.resolve_publication(page)
        self.assertEqual(new["article_published_at"], page["article_published_at"])
        self.assertEqual(new["feed_precision"], "day")
        self.assertEqual(editorial.timing(new, CUTOFF)["time_flags"], [])
        for untouched in [dict(row, source="other"), dict(row, feed_published_at="2026-12-15T12:00:01Z")]:
            self.assertEqual(editorial.resolve_publication(untouched), untouched)

    def test_deepmind_official_time_and_discovery_do_not_share_a_clock(self):
        row = article(source="deepmind", article_published_at="2026-12-15T13:00-08:00",
                      feed_published_at="2026-12-15T01:55-08:00", fetched_at="2026-12-15T14:04-08:00")
        cutoff = datetime.fromisoformat("2026-12-15T18:00-08:00")
        card = editorial.make_card(editorial.resolve_publication(row), cutoff)
        self.assertEqual(card["age_bucket"], "under_12h")
        self.assertEqual(card["time_flags"], ["article_feed_mismatch"])
        self.assertEqual(card["discovery_published_at"], row["feed_published_at"])
        for key, clock in [("published_local", "13:00"), ("discovery_local", "01:55"), ("fetched_local", "14:04")]:
            self.assertIn(clock, card[key])
            self.assertIn(clock, card["reason"])

    def test_fetch_never_substitutes_for_missing_publication_time(self):
        row = article(fetched_at="2026-12-16T12:00:00Z", article_published_at="2026-12-15T23:30")
        for fields, bucket in [({}, "unknown"), (dict(article_date="2026-12-16"), "date_only")]:
            card = editorial.make_card(row | fields, CUTOFF)
            self.assertIsNone(card["published_local"])
            self.assertEqual(card["age_bucket"], bucket)
            self.assertIn("抓取时间", card["reason"])
        feed = editorial.make_card(article(feed_published_at="2026-12-16T04:00:00Z"), CUTOFF)
        self.assertIsNone(feed["fetched_local"])
        self.assertEqual(feed["age_bucket"], "12_to_24h")
        self.assertEqual(feed["time_flags"], [])

    def test_snapshot_allows_fetch_at_cutoff_but_no_later(self):
        row = article(article_published_at="2026-12-16T14:30:00Z", fetched_at="2026-12-16T16:00:00Z")
        late = dict(row, fetched_at="2026-12-16T16:00:00.001Z")
        self.assertEqual(editorial.timing(late, CUTOFF)["time_flags"], ["fetched_after_cutoff"])
        self.assertIsNone(editorial.make_card(late, CUTOFF))
        [kept] = editorial.prepare([late, row], cutoff=CUTOFF)
        self.assertEqual(kept["fetched_at"], row["fetched_at"])

    def test_recent_reporting_crosses_midnight_and_quality_breaks_ties(self):
        rows = [
            article(1, article_published_at="2026-12-15T08:00-08:00", board_rank=1),
            article(2, article_published_at="2026-12-15T23:30-08:00", article_credit="Reporter"),
            article(3, article_published_at="2026-12-16T07:00-08:00"),
            article(4, article_published_at="2026-12-15T20:00-08:00", board_rank=1),
            article(5, article_date="2026-12-16"),
            article(6),
        ]
        cards = editorial.prepare(rows, cutoff=CUTOFF, limit=6)
        self.assertEqual(cards, editorial.prepare(reversed(rows), cutoff=CUTOFF, limit=6))
        self.assertEqual([c["age_bucket"] for c in cards],
                         ["under_12h", "under_12h", "date_only", "12_to_24h", "over_24h", "unknown"])
        self.assertEqual(cards[0]["hot_url"], rows[1]["hot_url"])

    def test_published_aliases_preserve_distinct_events_on_one_page(self):
        address = "https://paper.example/release"
        rows = [article(1, original_url=address, event_key="past"),
                article(2, canonical_url=address, event_key="new"),
                article(3, original_url=address + "?utm_source=feed", event_key="new")]
        [kept] = editorial.prepare(rows, cutoff=CUTOFF, previous=[(address, "past")])
        self.assertEqual(kept["event_key"], "new")
        self.assertEqual(kept["hot_url"], rows[1]["hot_url"])

    def test_previous_urls_copies_and_limits_apply_before_backfills(self):
        rows = [article(i) for i in range(10)]
        rows[1]["content"] = rows[0]["content"].upper()
        rows[2]["hot_label"] = "早报｜甲、乙、丙"
        previous = ["https://paper.example/news/3?utm_source=app#headline"]
        for limit in [0, 1, 2, 4, 7, 12]:
            cards = editorial.prepare(rows, cutoff=CUTOFF, previous=previous, limit=limit)
            self.assertEqual([c["id"] for c in cards], list(range(1, min(7, limit) + 1)))
            self.assertFalse({r["hot_url"] for r in rows[1:4]} & {r["hot_url"] for r in cards})
