import os
import secrets
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

# 在导入 app.core.security 前确保测试环境有合法强随机密钥
os.environ.setdefault("JWT_SECRET_KEY", secrets.token_hex(32))

from app.core.deps import is_admin_user, require_admin
from app.core.security import validate_jwt_secret
from app.main import app
from app.schemas.team import TeamCreate, TeamUpdate


class TestSecurityBatchA(unittest.TestCase):
    def test_validate_jwt_secret_rejects_weak_and_short(self):
        for bad in [
            None,
            "",
            "   ",
            "short-secret",
            "cs2-docker-dev-secret-change-me",
            "cs2-reminder-dev-secret-change-me-in-prod-2026",
            "please-change-this-secret-key-in-production",
        ]:
            with self.subTest(secret=bad):
                with self.assertRaises(RuntimeError):
                    validate_jwt_secret(bad)

        good = secrets.token_hex(32)
        self.assertEqual(validate_jwt_secret(good), good)

    def test_require_admin_checks_email_whitelist(self):
        admin_user = SimpleNamespace(email="Admin@Example.com")
        normal_user = SimpleNamespace(email="user@example.com")

        with patch.dict(os.environ, {"ADMIN_EMAILS": " boss@example.com , admin@example.com "}):
            self.assertTrue(is_admin_user(admin_user))  # type: ignore[arg-type]
            self.assertFalse(is_admin_user(normal_user))  # type: ignore[arg-type]
            self.assertIs(require_admin(admin_user), admin_user)  # type: ignore[arg-type]
            with self.assertRaises(HTTPException) as ctx:
                require_admin(normal_user)  # type: ignore[arg-type]
            self.assertEqual(ctx.exception.status_code, 403)

    def test_team_rejects_newlines_and_blank_name(self):
        for bad_name in ["NaVi\r\nBcc: evil@example.com", "FaZe\nClan", "   ", "Vitality\x00"]:
            with self.subTest(name=bad_name):
                with self.assertRaises(ValidationError):
                    TeamCreate(name=bad_name)
                with self.assertRaises(ValidationError):
                    TeamUpdate(name=bad_name)

        with self.assertRaises(ValidationError):
            TeamCreate(name="NaVi", short_name="Na\nVi")

        valid = TeamCreate(name="  Natus Vincere  ", short_name="  ", logo_url="   ")
        self.assertEqual(valid.name, "Natus Vincere")
        self.assertIsNone(valid.short_name)
        self.assertIsNone(valid.logo_url)

    def test_openapi_mutating_endpoints_require_auth_and_hide_window_param(self):
        paths = app.openapi()["paths"]
        protected = [
            ("/teams", "post"),
            ("/teams/{team_id}", "patch"),
            ("/teams/{team_id}", "delete"),
            ("/matches/sync", "post"),
            ("/reminders/run", "post"),
        ]
        for path, method in protected:
            with self.subTest(endpoint=f"{method.upper()} {path}"):
                op = paths[path][method]
                self.assertIn("security", op)
                self.assertTrue(op["security"])

        # 确保 POST /reminders/run 不再接收客户端传入的 remind_before_minutes
        run_params = paths["/reminders/run"]["post"].get("parameters", [])
        param_names = [p["name"] for p in run_params]
        self.assertNotIn("remind_before_minutes", param_names)


if __name__ == "__main__":
    unittest.main()
