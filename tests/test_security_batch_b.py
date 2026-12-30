import os
import secrets
import ssl
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import redis
from fastapi import BackgroundTasks, HTTPException

os.environ.setdefault("JWT_SECRET_KEY", secrets.token_hex(32))

from app.core.rate_limit import _reset_memory_limiter, enforce_rate_limit
from app.core.redis_client import get_redis_status
from app.core.security import _DUMMY_PASSWORD_HASH, verify_password_constant_time
from app.main import health_check_db
from app.routers.reminders import trigger_reminders
from app.services.email_sender import send_email


class FakeRateLimitRedis:
    def __init__(self):
        self.counts: dict[str, int] = {}

    def eval(self, _script: str, numkeys: int, key: str, window_seconds: int):
        assert numkeys == 1
        self.counts[key] = self.counts.get(key, 0) + 1
        return [self.counts[key], window_seconds]


class TestSecurityBatchB(unittest.TestCase):
    def setUp(self):
        _reset_memory_limiter()

    def test_rate_limit_memory_fallback(self):
        with patch("app.core.rate_limit.get_redis_client", return_value=None):
            enforce_rate_limit("login:ip", "1.2.3.4", limit=2, window_seconds=60)
            enforce_rate_limit("login:ip", "1.2.3.4", limit=2, window_seconds=60)
            with self.assertRaises(HTTPException) as ctx:
                enforce_rate_limit("login:ip", "1.2.3.4", limit=2, window_seconds=60)
            self.assertEqual(ctx.exception.status_code, 429)
            self.assertIn("Retry-After", ctx.exception.headers)

    def test_rate_limit_redis_lua(self):
        fake = FakeRateLimitRedis()
        with patch("app.core.rate_limit.get_redis_client", return_value=fake):
            enforce_rate_limit("register:ip", "5.6.7.8", limit=1, window_seconds=60)
            with self.assertRaises(HTTPException) as ctx:
                enforce_rate_limit("register:ip", "5.6.7.8", limit=1, window_seconds=60)
            self.assertEqual(ctx.exception.status_code, 429)

    def test_constant_time_verify_runs_dummy_and_handles_over_72_bytes(self):
        with patch("app.core.security.verify_password", return_value=True) as mock_vp:
            self.assertFalse(verify_password_constant_time("secret123", None))
            mock_vp.assert_called_once_with("secret123", _DUMMY_PASSWORD_HASH)

        over_72 = "密" * 30  # 90 UTF-8 bytes
        self.assertFalse(verify_password_constant_time(over_72, _DUMMY_PASSWORD_HASH))

    def test_smtp_uses_verified_ssl_context(self):
        base_env = {
            "EMAIL_MODE": "smtp",
            "SMTP_HOST": "smtp.example.com",
            "SMTP_USER": "bot@example.com",
            "SMTP_PASSWORD": "secret",
            "SMTP_FROM": "bot@example.com",
        }
        with patch.dict(os.environ, {**base_env, "SMTP_PORT": "465"}):
            with patch("app.services.email_sender.smtplib.SMTP_SSL") as mock_ssl:
                mock_ssl.return_value.__enter__.return_value = MagicMock()
                send_email("u@example.com", "sub", "body")
                ctx = mock_ssl.call_args.kwargs["context"]
                self.assertIsInstance(ctx, ssl.SSLContext)
                self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
                self.assertTrue(ctx.check_hostname)

        with patch.dict(os.environ, {**base_env, "SMTP_PORT": "587"}):
            with patch("app.services.email_sender.smtplib.SMTP") as mock_smtp:
                srv = MagicMock()
                mock_smtp.return_value.__enter__.return_value = srv
                send_email("u@example.com", "sub", "body")
                ctx = srv.starttls.call_args.kwargs["context"]
                self.assertIsInstance(ctx, ssl.SSLContext)
                self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
                self.assertTrue(ctx.check_hostname)

    def test_health_endpoints_hide_internal_errors(self):
        broken_redis = MagicMock()
        broken_redis.ping.side_effect = redis.ConnectionError("secret-host:6379 refused")
        with patch.dict(os.environ, {"REDIS_ENABLED": "true"}):
            with patch("app.core.redis_client.get_redis_client", return_value=broken_redis):
                st = get_redis_status()
                self.assertFalse(st["connected"])
                self.assertEqual(st["detail"], "unavailable")
                self.assertNotIn("secret-host", str(st))

        broken_db = MagicMock()
        broken_db.execute.side_effect = RuntimeError("mysql root@internal-db denied")
        with self.assertRaises(HTTPException) as ctx:
            health_check_db(broken_db)
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(ctx.exception.detail, "数据库连接不可用")
        self.assertNotIn("internal-db", str(ctx.exception.detail))

    def test_trigger_reminders_enqueues_background_task(self):
        bg = BackgroundTasks()
        res = trigger_reminders(background_tasks=bg, _admin=SimpleNamespace(email="a@b.com"))  # type: ignore[arg-type]
        self.assertEqual(res.status, "accepted")
        self.assertEqual(len(bg.tasks), 1)
        self.assertEqual(bg.tasks[0].func.__name__, "run_dispatch_reminders_job")


if __name__ == "__main__":
    unittest.main()
