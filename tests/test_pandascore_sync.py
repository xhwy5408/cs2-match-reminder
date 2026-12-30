import json
import os
import ssl
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "a" * 64)

from app.services.match_sync import (
    fetch_pandascore_matches,
    parse_pandascore_matches,
)


class FakeHTTPResponse:
    def __init__(self, payload: list[dict]):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class TestPandaScoreSync(unittest.TestCase):
    def test_parse_valid_and_skip_tbd_matches(self):
        sample = [
            {
                "id": 1001,
                "name": "NaVi vs FaZe",
                "status": "not_started",
                "number_of_games": 3,
                "begin_at": "2026-12-31T14:30:00Z",
                "scheduled_at": "2026-12-31T14:00:00Z",
                "league": {"name": "IEM"},
                "serie": {"full_name": "Katowice 2027"},
                "tournament": {"name": "Group A"},
                "opponents": [
                    {
                        "opponent": {
                            "id": 10,
                            "name": "Natus Vincere",
                            "acronym": "NAVI",
                            "image_url": "https://cdn.pandascore.co/navi.png",
                        }
                    },
                    {
                        "opponent": {
                            "id": 20,
                            "name": "FaZe Clan",
                            "acronym": "FaZe",
                            "image_url": "javascript:alert(1)",
                        }
                    },
                ],
            },
            {
                "id": 1002,
                "status": "running",
                "number_of_games": 5,
                "begin_at": None,
                "scheduled_at": "2026-12-30T12:00:00Z",
                "league": {"name": "BLAST"},
                "serie": {"full_name": "BLAST"},
                "tournament": {"name": "Grand Final"},
                "opponents": [
                    {"opponent": {"id": 30, "name": "Team Vitality", "acronym": "VIT"}},
                    {"opponent": {"id": 40, "name": "G2 Esports", "acronym": "G2"}},
                ],
            },
            {
                "id": 1003,
                "status": "not_started",
                "begin_at": "2026-12-31T18:00:00Z",
                "opponents": [{"opponent": {"id": 10, "name": "Natus Vincere"}}],
            },
        ]

        matches, skipped = parse_pandascore_matches(sample)
        self.assertEqual(len(matches), 2)
        self.assertEqual(skipped, 1)

        m1 = matches[0]
        self.assertEqual(m1.external_id, "ps-match-1001")
        self.assertEqual(m1.tournament_name, "IEM - Katowice 2027 - Group A")
        self.assertEqual(m1.status, "upcoming")
        self.assertEqual(m1.bo_format, 3)
        self.assertEqual(m1.start_time_utc, datetime(2026, 12, 31, 14, 30, 0))
        self.assertEqual(m1.team_a.external_id, "ps-team-10")
        self.assertEqual(m1.team_a.short_name, "NAVI")
        self.assertEqual(m1.team_a.logo_url, "https://cdn.pandascore.co/navi.png")
        # 危险协议队标应被丢弃
        self.assertIsNone(m1.team_b.logo_url)

        m2 = matches[1]
        self.assertEqual(m2.status, "live")
        self.assertEqual(m2.bo_format, 5)
        self.assertEqual(m2.tournament_name, "BLAST - Grand Final")
        self.assertEqual(m2.start_time_utc, datetime(2026, 12, 30, 12, 0, 0))

    def test_fetch_requires_token_and_deduplicates_with_ssl(self):
        with patch.dict(os.environ, {"PANDASCORE_API_TOKEN": ""}):
            with self.assertRaises(RuntimeError):
                fetch_pandascore_matches()

        shared = {
            "id": 2001,
            "status": "running",
            "number_of_games": 3,
            "begin_at": "2026-12-30T15:00:00Z",
            "league": {"name": "ESL"},
            "opponents": [
                {"opponent": {"id": 1, "name": "Team A", "acronym": "TA"}},
                {"opponent": {"id": 2, "name": "Team B", "acronym": "TB"}},
            ],
        }

        def fake_urlopen(req, timeout=15, context=None):
            self.assertEqual(req.get_header("Authorization"), "Bearer test-secret-token")
            self.assertIsInstance(context, ssl.SSLContext)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(context.check_hostname)
            self.assertEqual(timeout, 15)
            return FakeHTTPResponse([shared])

        with patch.dict(
            os.environ,
            {"PANDASCORE_API_TOKEN": "test-secret-token", "PANDASCORE_PAGE_SIZE": "30"},
        ):
            with patch("app.services.match_sync.urllib_request.urlopen", side_effect=fake_urlopen):
                matches, skipped = fetch_pandascore_matches()

        self.assertEqual(len(matches), 1)
        self.assertEqual(skipped, 0)
        self.assertEqual(matches[0].external_id, "ps-match-2001")


if __name__ == "__main__":
    unittest.main()
