import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


def mask_email(email: str) -> str:
    """对日志中的邮箱地址做脱敏处理（例如 player1@example.com -> pl***@example.com）。"""
    if "@" not in email:
        return "***"
    local, domain = email.rsplit("@", 1)
    prefix = local[:1] if len(local) <= 2 else local[:2]
    return f"{prefix}***@{domain}"


def send_email(to_email: str, subject: str, body: str) -> None:
    """
    发送提醒邮件（通过 .env 中的 EMAIL_MODE 切换模式）：
    - console（默认）：在终端打印邮件内容，适合本地开发与自动化测试
    - smtp：使用 Python 标准库 smtplib 发送真实邮件（支持 465 SSL 与 587 STARTTLS）
    """
    mode = os.getenv("EMAIL_MODE", "console").strip().lower()

    if mode == "console":
        masked_to = mask_email(to_email)
        banner = (
            "\n"
            + "=" * 60
            + f"\n[模拟发信 / EMAIL_MODE=console]\n收件人: {masked_to}\n主  题: {subject}\n正  文:\n{body}\n"
            + "=" * 60
        )
        print(banner, flush=True)
        logger.info("Simulated email sent to %s | subject=%s", masked_to, subject)
        return

    if mode != "smtp":
        raise ValueError(f"不支持的 EMAIL_MODE 配置: {mode}（仅支持 console 或 smtp）")

    smtp_host = os.getenv("SMTP_HOST", "").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "465"))
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_password = os.getenv("SMTP_PASSWORD", "").strip()
    smtp_from = os.getenv("SMTP_FROM", "").strip() or smtp_user

    if not smtp_host or not smtp_user or not smtp_password:
        raise RuntimeError("SMTP 模式需要配置 SMTP_HOST、SMTP_USER、SMTP_PASSWORD")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp_from
    msg["To"] = to_email
    msg.set_content(body)

    # 显式启用 TLS 证书与主机名校验，防止 SMTP 中间人窃取凭据
    ssl_context = ssl.create_default_context()

    if smtp_port == 465:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=15, context=ssl_context) as server:
            server.login(smtp_user, smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
            server.ehlo()
            server.starttls(context=ssl_context)
            server.login(smtp_user, smtp_password)
            server.send_message(msg)
