"""QR code images.

Two kinds of QR are made here:
  * the UPI payment QR (buyer scans it with Google Pay / PhonePe / Paytm)
  * the ticket QR (gate staff scan it)

Both are returned either as PNG bytes (for downloads and email attachments)
or as a `data:` URL (so the browser can show it with no extra request).
"""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

import qrcode
from PIL import Image, ImageDraw, ImageFont
from qrcode.constants import ERROR_CORRECT_M

from app.config import settings


def png_bytes(data: str, box_size: int = 10, border: int = 2) -> bytes:
    """Make a QR code PNG for any text."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=box_size,
        border=border,
    )
    qr.add_data(data)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def data_url(data: str, box_size: int = 10) -> str:
    """Same QR code, as a data:image/png;base64,... string."""
    encoded = base64.b64encode(png_bytes(data, box_size=box_size)).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def upi_link(amount: int, order_id: str) -> str:
    """The standard UPI payment link.

    upi://pay?pa=<upi id>&pn=<payee name>&am=<amount>.00&cu=INR&tn=<order id>
    The amount is fixed in the link, so the UPI app shows it already filled in.
    """
    payee = quote(settings.upi_payee_name, safe="")
    upi_id = quote(settings.upi_id, safe="@.-_")
    note = quote(order_id, safe="-")
    return f"upi://pay?pa={upi_id}&pn={payee}&am={amount}.00&cu=INR&tn={note}"


# --------------------------------------------------------------------------
# the ticket image that is emailed and downloaded
# --------------------------------------------------------------------------

_FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial.ttf",            # macOS
    "/Library/Fonts/Arial.ttf",
    "C:/Windows/Fonts/arial.ttf",                              # Windows
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",         # Linux
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """A readable font on Windows, macOS and Linux.

    Pillow's built-in font is used if no system font is found, so the image
    is never broken just because a machine has different fonts.
    """
    for path in _FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def _wrap(draw: "ImageDraw.ImageDraw", text: str, font, max_width: int) -> list[str]:
    """Break one line into as many as it needs to fit inside max_width.

    Venue addresses are long and vary by show, so the ticket cannot assume
    anything fits. Splitting on spaces keeps words whole; a single word that
    is still too wide is left alone rather than chopped mid-word.
    """
    words = (text or "").split()
    if not words:
        return [""]

    def width_of(line: str) -> int:
        return draw.textbbox((0, 0), line, font=font)[2]

    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = f"{current} {word}"
        if width_of(trial) <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def ticket_png(
    qr_text: str,
    ticket_id: str,
    seats: int,
    tier_name: str | None = None,
    coupon_value: int = 0,
) -> bytes:
    """The ticket as one PNG: QR code on top, details printed below it.

    This is what the buyer downloads and what is attached to the email, so it
    still works if they have no internet at the gate.
    """
    from app.config import settings as live_settings
    from app.timeutils import pretty_datetime

    qr_image = Image.open(BytesIO(png_bytes(qr_text, box_size=10, border=2))).convert("RGB")
    qr_size = qr_image.size[0]

    width = max(qr_size, 520)
    padding = 28
    lines = [(live_settings.event_name, 30)]
    if tier_name:
        # The gate and the food stall both read this, so it goes in big text
        # right under the event name.
        lines.append((tier_name.upper(), 26))
    lines += [
        (pretty_datetime(live_settings.event_date), 22),
        (live_settings.event_venue, 20),
        (ticket_id, 26),
        (f"Seats: {seats}", 22),
    ]
    if coupon_value > 0:
        # The stall reads this line, so it is the value, not the rupees paid.
        lines.append((f"Benefit coupon: Rs {coupon_value:,}", 22))
    lines.append(("Show this QR at the gate. It works only once.", 17))

    # Wrap first, then size the picture, so a long venue cannot run off the
    # edge. Measuring needs a canvas, so a throwaway one is used for it.
    ruler = ImageDraw.Draw(Image.new("RGB", (width, 10), "white"))
    text_width_limit = width - (padding * 2)
    wrapped: list[tuple[str, int, bool]] = []     # text, size, is the last line
    for index, (text, size) in enumerate(lines):
        last = index == len(lines) - 1
        for piece in _wrap(ruler, text, _font(size), text_width_limit):
            wrapped.append((piece, size, last))

    text_height = sum(size + 12 for _text, size, _last in wrapped)
    height = padding + qr_size + 18 + text_height + padding

    canvas = Image.new("RGB", (width, height), "white")
    canvas.paste(qr_image, ((width - qr_size) // 2, padding))

    draw = ImageDraw.Draw(canvas)
    y = padding + qr_size + 18
    for text, size, last in wrapped:
        font = _font(size)
        text_width = draw.textbbox((0, 0), text, font=font)[2]
        colour = "#71717a" if last else "black"
        draw.text(((width - text_width) // 2, y), text, fill=colour, font=font)
        y += size + 12

    # A thin border so the ticket looks like a ticket when printed.
    draw.rectangle([(1, 1), (width - 2, height - 2)], outline="#18181b", width=2)

    buffer = BytesIO()
    canvas.save(buffer, format="PNG")
    return buffer.getvalue()
