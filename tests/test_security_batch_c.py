import asyncio
import os
import secrets
import unittest

from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.requests import Request

os.environ.setdefault("JWT_SECRET_KEY", secrets.token_hex(32))

from app.main import STATIC_DIR, RootPathSafeStaticFiles, app, security_middleware
from app.schemas.team import TeamCreate, TeamUpdate
from app.schemas.user import UserRegister
from app.services.email_sender import mask_email


def _make_request(path: str, headers: list[tuple[bytes, bytes]] | None = None) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": headers or [],
    }
    return Request(scope)


class TestSecurityBatchC(unittest.TestCase):
    def test_user_register_enforces_72_utf8_bytes(self):
        # 25 个汉字 = 75 UTF-8 字节（虽然只有 25 个字符，仍必须被拒绝）
        with self.assertRaises(ValidationError):
            UserRegister(username="alice", email="alice@example.com", password="密" * 25)

        # 24 个汉字 = 72 UTF-8 字节（边界合法）
        ok = UserRegister(username="alice", email="alice@example.com", password="密" * 24)
        self.assertEqual(len(ok.password.encode("utf-8")), 72)

    def test_team_logo_url_restricts_scheme(self):
        for bad in [
            "javascript:alert(1)",
            "ftp://example.com/logo.png",
            "data:image/png;base64,aaaa",
            "//evil.com/x.png",
            "not-a-url",
        ]:
            with self.subTest(url=bad):
                with self.assertRaises(ValidationError):
                    TeamCreate(name="NaVi", logo_url=bad)
                with self.assertRaises(ValidationError):
                    TeamUpdate(logo_url=bad)

        t = TeamCreate(name="NaVi", logo_url="https://example.com/navi.png")
        self.assertEqual(t.logo_url, "https://example.com/navi.png")
        t_none = TeamCreate(name="FaZe", logo_url="   ")
        self.assertIsNone(t_none.logo_url)

    def test_mask_email(self):
        self.assertEqual(mask_email("player1@example.com"), "pl***@example.com")
        self.assertEqual(mask_email("ab@example.com"), "a***@example.com")
        self.assertEqual(mask_email("a@b.cn"), "a***@b.cn")
        self.assertEqual(mask_email("invalid"), "***")

    def test_openapi_query_param_bounds(self):
        paths = app.openapi()["paths"]
        matches_params = {p["name"]: p["schema"] for p in paths["/matches"]["get"]["parameters"]}
        status_schema = matches_params["status"]
        enum_values = status_schema.get("enum") or next(
            (s.get("enum") for s in status_schema.get("anyOf", []) if "enum" in s), None
        )
        self.assertEqual(enum_values, ["upcoming", "live", "finished", "cancelled"])
        self.assertEqual(matches_params["skip"]["maximum"], 10000)

        teams_params = {p["name"]: p["schema"] for p in paths["/teams"]["get"]["parameters"]}
        kw_schema = teams_params["keyword"]
        max_len = kw_schema.get("maxLength") or next(
            (s.get("maxLength") for s in kw_schema.get("anyOf", []) if "maxLength" in s), None
        )
        self.assertEqual(max_len, 64)

    def test_security_middleware_headers_and_body_limit(self):
        async def ok_next(_req):
            return JSONResponse({"ok": True})

        resp = asyncio.run(security_middleware(_make_request("/health"), ok_next))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(resp.headers["X-Frame-Options"], "DENY")
        self.assertEqual(resp.headers["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertIn("default-src 'self'", resp.headers["Content-Security-Policy"])

        docs_resp = asyncio.run(security_middleware(_make_request("/cs2/docs"), ok_next))
        self.assertNotIn("Content-Security-Policy", docs_resp.headers)

        too_big = asyncio.run(
            security_middleware(
                _make_request("/teams", headers=[(b"content-length", b"5000000")]),
                ok_next,
            )
        )
        self.assertEqual(too_big.status_code, 413)

    def test_static_files_resolves_under_stripped_root_path(self):
        sf = RootPathSafeStaticFiles(directory=STATIC_DIR)

        rel_css = sf.get_path({"path": "/static/styles.css", "root_path": "/cs2/static"})
        self.assertEqual(rel_css, "styles.css")
        _, stat_css = sf.lookup_path(rel_css)
        self.assertIsNotNone(stat_css)

        rel_js = sf.get_path({"path": "/static/app.js", "root_path": "/cs2/static"})
        self.assertEqual(rel_js, "app.js")
        _, stat_js = sf.lookup_path(rel_js)
        self.assertIsNotNone(stat_js)

        # 未剥离前缀时同样兼容
        rel_unstripped = sf.get_path({"path": "/cs2/static/styles.css", "root_path": "/cs2/static"})
        self.assertEqual(rel_unstripped, "styles.css")


if __name__ == "__main__":
    unittest.main()
