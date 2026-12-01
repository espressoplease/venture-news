import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import venture_service as vs


class VentureServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "venture.sqlite3"
        vs.import_rounds_list(
            [
                {
                    "company": "Alpha Robotics",
                    "domain": "alpharobotics.ai",
                    "description": "Autonomous factory arms.",
                    "sector": "Robotics",
                    "hq": "San Francisco, CA",
                    "announced_date": "2026-12-01",
                    "amount_usd": 45_000_000,
                    "stage": "Series A",
                    "lead_investors": ["Sequoia Capital"],
                    "investors": ["Sequoia Capital", "Index Ventures"],
                    "founders": [{"name": "Ada Lovelace", "role": "CEO"}],
                    "news_links": [{"title": "Alpha raises $45M", "url": "https://techcrunch.com/alpha", "source": "TechCrunch"}],
                },
                {
                    "company": "Beta Bio",
                    "domain": "betabio.com",
                    "description": "Generative therapeutics.",
                    "sector": "Bio & Health",
                    "announced_date": "2026-11-23",
                    "amount_usd": 8_000_000,
                    "stage": "Seed",
                    "lead_investors": ["Benchmark"],
                    "investors": ["Benchmark"],
                    "founders": [{"name": "Grace Hopper", "role": "CTO"}],
                    "news_links": [{"title": "Beta raises $8M", "url": "https://tech.eu/beta", "source": "Tech.eu"}],
                },
                {
                    "company": "Alpha Robotics",
                    "domain": "alpharobotics.ai",
                    "announced_date": "2026-09-15",
                    "amount_usd": 10_000_000,
                    "stage": "Seed",
                    "lead_investors": ["Index Ventures"],
                },
            ],
            db_path=self.db,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_week_window_and_time_travel(self):
        w0 = vs.query_rounds(range_key="1w", offset=0, anchor_str="2026-12-01", db_path=self.db)
        self.assertTrue(w0["ok"])
        self.assertEqual(w0["roundCount"], 1)
        self.assertEqual(w0["rounds"][0]["company"]["name"], "Alpha Robotics")
        self.assertTrue(w0["hasPrev"])
        self.assertFalse(w0["hasNext"])

        w1 = vs.query_rounds(range_key="1w", offset=1, anchor_str="2026-12-01", db_path=self.db)
        self.assertEqual(w1["roundCount"], 1)
        self.assertEqual(w1["rounds"][0]["company"]["name"], "Beta Bio")
        self.assertTrue(w1["hasNext"])
        self.assertTrue(w1["hasPrev"])

    def test_stage_and_people_search(self):
        seed = vs.query_rounds(range_key="3mo", offset=0, stage="seed", anchor_str="2026-12-01", db_path=self.db)
        self.assertEqual(seed["roundCount"], 2)

        by_founder = vs.query_rounds(range_key="all", query="Grace Hopper", anchor_str="2026-12-01", db_path=self.db)
        self.assertEqual(by_founder["roundCount"], 1)
        self.assertEqual(by_founder["rounds"][0]["company"]["name"], "Beta Bio")

    def test_company_dossier_history_and_favicon(self):
        dossier = vs.query_company("alpha-robotics", db_path=self.db)
        self.assertTrue(dossier["ok"])
        self.assertEqual(len(dossier["rounds"]), 2)
        self.assertEqual(dossier["company"]["totalRaisedDisplay"], "$55M")
        self.assertIn("alpharobotics.ai", dossier["company"]["faviconUrl"])

    def test_idempotent_reimport(self):
        vs.import_rounds_list(
            [
                {
                    "company": "Alpha Robotics",
                    "announced_date": "2026-12-01",
                    "amount_usd": 45_000_000,
                    "stage": "Series A",
                    "news_links": [{"title": "Second article", "url": "https://bloomberg.com/alpha", "source": "Bloomberg"}],
                }
            ],
            db_path=self.db,
        )
        dossier = vs.query_company("alpha-robotics", db_path=self.db)
        self.assertEqual(len(dossier["rounds"]), 2)
        self.assertEqual(len(dossier["rounds"][0]["newsLinks"]), 2)


if __name__ == "__main__":
    unittest.main()
