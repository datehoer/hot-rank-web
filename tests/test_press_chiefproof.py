"""Model edition labels and editorial proof notes."""

import json
from pathlib import Path
import tempfile
import unittest

from hotrank.press.chiefproof import inspect
from hotrank.press.layout import read_issue
from tests.test_press_layout import sample


class ChiefProofTest(unittest.TestCase):
    def test_model_names_and_original_variants(self):
        issue = sample()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "issue.json"
            accepted = ("自动版", "主编版", "C1 · Sol", "C2 · Hydrogen", "C3 · Carbon",
                        "C4 · Astra", "C5 · Flash", "C6 · Neon")
            ignored = (None, "C0 · Sol", "C1 · Sol\n", "C7 · <b>", "C8 · abcdefghijklm")
            for label in accepted + ignored:
                with self.subTest(label=label):
                    path.write_text(json.dumps(dict(issue, variant=label)), encoding="utf8")
                    expected = label if label in accepted else None
                    self.assertEqual(read_issue(path).get("variant"), expected)

    def test_short_spill_and_image_position(self):
        issue = sample(2)
        issue["articles"][1].update(section="最后一页", image="ending.png")
        stats = {"body_pages": 3, "toc": [
            {"id": "story-0", "start": 1, "end": 1, "cover_lines": 2},
            {"id": "story-1", "start": 2, "end": 3, "image_page": 2, "end_lines": 4}]}
        proof = inspect(issue, stats)
        self.assertEqual(proof["image_pages"], {"story-1": 2})
        self.assertEqual(len(proof["issues"]), 1)
        self.assertIn("仅余 4 行", proof["issues"][0])
        stats["toc"][1]["end_lines"] = 20
        self.assertEqual(inspect(issue, stats)["issues"], [])
        stats["toc"][1]["image_page"] = 3
        self.assertIn("配图", inspect(issue, stats)["issues"][0])

    def test_lonely_line_and_overlong_cover(self):
        issue = sample()
        issue["articles"][0]["title"] = "长" * 29
        stats = {"body_pages": 2, "toc": [
            {"id": "story-0", "start": 1, "end": 2, "lonely_line_page": 2}]}
        title, line = inspect(issue, stats)["issues"]
        self.assertIn("29 字", title)
        self.assertIn("第 2 页", line)
        stats["toc"][0]["id"] = "wrong"
        with self.assertRaises(ValueError):
            inspect(issue, stats)

    def test_review_job_uses_actual_pdf_pages_and_replays(self):
        from unittest.mock import patch
        from hotrank.press.chiefproof import job

        issue = sample(4)
        issue["articles"][1]["image"] = "inside.jpg"
        issue["articles"][-1].update(section="最后一页", image="end.jpg")
        stats = {"body_pages": 6, "toc_pages": 2, "toc": [
            {"id": f"story-{i}", "start": i + 2, "end": i + 2} for i in range(4)]}
        stats["toc"][0]["start"] = 1
        stats["toc"][1]["image_page"] = 3
        stats["toc"][-1].update(image_page=5, end=6, end_lines=3)
        with patch("hotrank.press.chiefproof._jpeg", side_effect=lambda pdf, n: str(n)):
            args = job(issue, stats, "test-model", "sample.pdf")
            self.assertEqual(args, job(issue, stats, "test-model", "another.pdf"))
        self.assertEqual(args["images"], ["1", "6", "8"])
        self.assertIn("仅余 3 行", args["prompt"])
        self.assertIn(issue["articles"][1]["title"], args["prompt"])
        self.assertEqual(args["model"], "test-model")
        self.assertEqual(args["schema"]["required"], ["notes", "verdict"])
        self.assertFalse(args["schema"]["additionalProperties"])
