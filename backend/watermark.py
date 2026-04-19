"""Watermarking utilities — PDF, images, and text/metadata fallback."""
from __future__ import annotations
import io
from typing import Tuple

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter


def _wm_text(wallet: str, email: str, timestamp: str) -> str:
    return f"ObsidianVault • {wallet[:10]}...{wallet[-6:]} • {email} • {timestamp}"


def watermark_pdf(data: bytes, wallet: str, email: str, timestamp: str) -> bytes:
    try:
        reader = PdfReader(io.BytesIO(data))
        writer = PdfWriter()
        text = _wm_text(wallet, email, timestamp)
        for page in reader.pages:
            w = float(page.mediabox.width)
            h = float(page.mediabox.height)
            buf = io.BytesIO()
            c = canvas.Canvas(buf, pagesize=(w, h))
            c.saveState()
            c.setFillAlpha(0.18)
            c.setFillColorRGB(1, 0.2, 0.2)
            c.setFont("Helvetica-Bold", max(18, int(w / 35)))
            c.translate(w / 2, h / 2)
            c.rotate(35)
            c.drawCentredString(0, 0, "CONFIDENTIAL • TRACED")
            c.restoreState()
            c.saveState()
            c.setFillAlpha(0.6)
            c.setFillColorRGB(0.1, 0.1, 0.1)
            c.setFont("Helvetica", 8)
            c.drawString(20, 15, text)
            c.drawRightString(w - 20, 15, "ObsidianVault Watermark")
            c.restoreState()
            c.showPage()
            c.save()
            overlay = PdfReader(io.BytesIO(buf.getvalue())).pages[0]
            page.merge_page(overlay)
            writer.add_page(page)
        writer.add_metadata({
            "/ObsidianWallet": wallet,
            "/ObsidianUser": email,
            "/ObsidianTimestamp": timestamp,
        })
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    except Exception:
        return data  # fail-open, return original


def watermark_image(data: bytes, wallet: str, email: str, timestamp: str, ext: str) -> bytes:
    try:
        img = Image.open(io.BytesIO(data)).convert("RGBA")
        overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", max(14, img.size[0] // 40))
            small_font = ImageFont.truetype("DejaVuSans.ttf", max(10, img.size[0] // 70))
        except Exception:
            font = ImageFont.load_default()
            small_font = ImageFont.load_default()
        text = _wm_text(wallet, email, timestamp)
        # Diagonal repeated watermark
        diag = "CONFIDENTIAL • TRACED"
        for y in range(-img.size[1], img.size[1] * 2, max(80, img.size[1] // 6)):
            for x in range(-img.size[0], img.size[0] * 2, max(250, img.size[0] // 3)):
                draw.text((x, y), diag, fill=(255, 60, 60, 55), font=font)
        # Bottom strip
        strip_h = max(20, img.size[1] // 30)
        draw.rectangle([(0, img.size[1] - strip_h), (img.size[0], img.size[1])], fill=(0, 0, 0, 180))
        draw.text((8, img.size[1] - strip_h + 3), text, fill=(240, 240, 240, 255), font=small_font)
        out_img = Image.alpha_composite(img, overlay)
        buf = io.BytesIO()
        fmt = "PNG" if ext.lower() in ("png", "webp") else "JPEG"
        if fmt == "JPEG":
            out_img = out_img.convert("RGB")
        out_img.save(buf, format=fmt, quality=90)
        return buf.getvalue()
    except Exception:
        return data


def watermark_text(data: bytes, wallet: str, email: str, timestamp: str) -> bytes:
    header = (
        f"# ObsidianVault Watermark\n"
        f"# Wallet: {wallet}\n"
        f"# User:   {email}\n"
        f"# Time:   {timestamp}\n"
        f"# ---------- File content below ----------\n"
    ).encode()
    footer = (
        f"\n# ---------- End of content ----------\n"
        f"# Traced by ObsidianVault — Confidential\n"
    ).encode()
    return header + data + footer


def apply_watermark(data: bytes, content_type: str, filename: str, wallet: str, email: str, timestamp: str) -> Tuple[bytes, str]:
    """Return (watermarked bytes, new content_type)."""
    ct = (content_type or "").lower()
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if "pdf" in ct or ext == "pdf":
        return watermark_pdf(data, wallet, email, timestamp), "application/pdf"
    if ct.startswith("image/") or ext in ("png", "jpg", "jpeg", "webp"):
        return watermark_image(data, wallet, email, timestamp, ext or "png"), content_type or "image/png"
    # Fallback: add metadata overlay for text-like, or just metadata
    return watermark_text(data, wallet, email, timestamp), content_type or "application/octet-stream"
