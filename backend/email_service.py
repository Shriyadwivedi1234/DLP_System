"""Email notifications via Resend (non-blocking)."""
from __future__ import annotations
import asyncio
import logging
import os
from typing import Optional

import resend

logger = logging.getLogger("obsidian.email")

_API_KEY = os.environ.get("RESEND_API_KEY", "")
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "onboarding@resend.dev")
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "")

if _API_KEY:
    resend.api_key = _API_KEY


def _base_template(title: str, body_html: str, accent: str = "#2563eb") -> str:
    return f"""
<!DOCTYPE html>
<html>
<body style="margin:0;padding:0;background-color:#09090b;font-family: 'IBM Plex Sans', Arial, sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background-color:#09090b;padding:32px 0;">
    <tr><td align="center">
      <table width="560" cellpadding="0" cellspacing="0" style="background-color:#0a0a0a;border:1px solid #27272a;">
        <tr><td style="padding:24px;border-bottom:1px solid #27272a;">
          <div style="font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:0.2em;color:#71717a;text-transform:uppercase;">ObsidianVault</div>
          <div style="font-family:'IBM Plex Mono',monospace;font-size:22px;color:#fafafa;margin-top:4px;font-weight:700;">{title}</div>
        </td></tr>
        <tr><td style="padding:24px;color:#d4d4d8;font-size:14px;line-height:1.7;">
          {body_html}
        </td></tr>
        <tr><td style="padding:16px 24px;border-top:1px solid #27272a;">
          <div style="font-family:'IBM Plex Mono',monospace;font-size:10px;color:{accent};letter-spacing:0.15em;text-transform:uppercase;">[ OBSIDIAN LEDGER ENTRY ]</div>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>
"""


async def send_email(to: str, subject: str, html: str) -> Optional[str]:
    if not _API_KEY or not to:
        logger.warning("Resend API key or recipient missing; skipping email")
        return None
    params = {"from": SENDER_EMAIL, "to": [to], "subject": subject, "html": html}
    try:
        resp = await asyncio.to_thread(resend.Emails.send, params)
        logger.info(f"Email sent id={resp.get('id')} to={to}")
        return resp.get("id")
    except Exception as e:
        logger.error(f"Resend send failed: {e}")
        return None


# ============ High level notifications ============

async def notify_download(file_name: str, user_email: str, user_wallet: str, timestamp: str, tx_hash: str):
    if not ADMIN_EMAIL:
        return
    body = f"""
      <p><strong style="color:#f5f5f5;">A file has been downloaded.</strong></p>
      <table width="100%" style="border-collapse:collapse;margin-top:12px;font-family:'IBM Plex Mono',monospace;font-size:12px;">
        <tr><td style="padding:8px 0;border-bottom:1px solid #27272a;color:#71717a;">FILE</td>
            <td style="padding:8px 0;border-bottom:1px solid #27272a;color:#fafafa;">{file_name}</td></tr>
        <tr><td style="padding:8px 0;border-bottom:1px solid #27272a;color:#71717a;">USER</td>
            <td style="padding:8px 0;border-bottom:1px solid #27272a;color:#fafafa;">{user_email}</td></tr>
        <tr><td style="padding:8px 0;border-bottom:1px solid #27272a;color:#71717a;">WALLET</td>
            <td style="padding:8px 0;border-bottom:1px solid #27272a;color:#fafafa;">{user_wallet}</td></tr>
        <tr><td style="padding:8px 0;border-bottom:1px solid #27272a;color:#71717a;">TIME</td>
            <td style="padding:8px 0;border-bottom:1px solid #27272a;color:#fafafa;">{timestamp}</td></tr>
        <tr><td style="padding:8px 0;color:#71717a;">TX HASH</td>
            <td style="padding:8px 0;color:#10b981;word-break:break-all;">{tx_hash}</td></tr>
      </table>
      <p style="margin-top:16px;color:#a1a1aa;font-size:13px;">The file has been watermarked with the recipient's wallet, email, and timestamp for leak tracing.</p>
    """
    await send_email(ADMIN_EMAIL, f"[OBSIDIAN] Download Alert — {file_name}", _base_template("Download Alert", body, "#f59e0b"))


async def notify_user_registered(user_email: str, wallet: str, role: str):
    if not ADMIN_EMAIL:
        return
    body = f"""
      <p>A new user has requested access to <strong style="color:#f5f5f5;">ObsidianVault</strong>.</p>
      <table width="100%" style="border-collapse:collapse;margin-top:12px;font-family:'IBM Plex Mono',monospace;font-size:12px;">
        <tr><td style="padding:8px 0;border-bottom:1px solid #27272a;color:#71717a;">EMAIL</td>
            <td style="padding:8px 0;border-bottom:1px solid #27272a;color:#fafafa;">{user_email}</td></tr>
        <tr><td style="padding:8px 0;border-bottom:1px solid #27272a;color:#71717a;">WALLET</td>
            <td style="padding:8px 0;border-bottom:1px solid #27272a;color:#fafafa;">{wallet}</td></tr>
        <tr><td style="padding:8px 0;color:#71717a;">REQUESTED ROLE</td>
            <td style="padding:8px 0;color:#fafafa;">{role.upper()}</td></tr>
      </table>
      <p style="margin-top:16px;color:#a1a1aa;">Review and approve in the Admin Center.</p>
    """
    await send_email(ADMIN_EMAIL, f"[OBSIDIAN] New registration — {user_email}", _base_template("New Registration", body, "#2563eb"))


async def notify_user_approved(user_email: str, role: str):
    body = f"""
      <p>Your access to <strong style="color:#f5f5f5;">ObsidianVault</strong> has been approved.</p>
      <p>You now have the role: <strong style="color:#10b981;font-family:'IBM Plex Mono',monospace;">{role.upper()}</strong></p>
      <p style="color:#a1a1aa;">Reconnect your wallet to continue.</p>
    """
    await send_email(user_email, "[OBSIDIAN] Access approved", _base_template("Access Approved", body, "#10b981"))
