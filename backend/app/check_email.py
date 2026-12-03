"""Send one test email, to check the SMTP settings in .env.

    python -m app.check_email you@example.com

It does not touch the database. It only tries to send, and explains the
error in simple English if it fails.
"""

from __future__ import annotations

import smtplib
import sys

from app.config import settings
from app.services.mailer import BuiltEmail, _send_over_smtp

HINTS = {
    535: (
        "Gmail refused the username or password.\n"
        "  * SMTP_PASSWORD must be a 16-letter Gmail APP PASSWORD, not your normal password.\n"
        "  * Make one at https://myaccount.google.com/apppasswords\n"
        "    (2-Step Verification must be ON for that page to work).\n"
        "  * Remove the spaces from the app password."
    ),
    534: "Gmail wants an app password. Turn on 2-Step Verification and make one.",
}


def main(argv: list[str]) -> int:
    if not argv:
        print("Who should get the test email?")
        print("  python -m app.check_email you@example.com")
        return 2

    to_address = argv[0]
    print(f"Mode     : EMAIL_MODE={settings.email_mode}")
    print(f"Server   : {settings.smtp_host}:{settings.smtp_port} (STARTTLS)")
    print(f"Username : {settings.smtp_user}")
    print(f"From     : {settings.email_from}")
    print(f"To       : {to_address}")
    print()

    if settings.email_mode != "smtp":
        print("EMAIL_MODE is not 'smtp', so the app only saves emails to the outbox.")
        print("This test will still try to send, so you can check the settings.")
        print()
    if not settings.smtp_password:
        print("SMTP_PASSWORD is empty in .env. Put your Gmail app password there first.")
        return 1

    test = BuiltEmail(
        kind="test",
        to_address=to_address,
        subject=f"Test email from {settings.event_name}",
        text=(
            "This is a test from your ticket system.\n"
            "If you can read this, tickets will reach your buyers.\n"
        ),
        html_preview="<p>test</p>",
        html_send=(
            "<p style='font-family:Arial,sans-serif;font-size:16px'>"
            "This is a <strong>test</strong> from your ticket system.<br>"
            "If you can read this, tickets will reach your buyers.</p>"
        ),
    )

    try:
        _send_over_smtp(test)
    except smtplib.SMTPAuthenticationError as error:
        print(f"FAILED to log in ({error.smtp_code}).")
        print(HINTS.get(error.smtp_code, error.smtp_error.decode(errors="replace")))
        return 1
    except Exception as error:  # noqa: BLE001 - show the reason, do not crash
        print(f"FAILED: {type(error).__name__}: {error}")
        print("Check SMTP_HOST, SMTP_PORT and your internet connection.")
        return 1

    print(f"Sent. Look in the inbox of {to_address} (also check the spam folder).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
