"""Send one test WhatsApp message, to check the settings in .env.

    python -m app.check_whatsapp 9876543210

It does not touch the database. It uploads a sample QR picture, sends it,
and explains the error in simple English if Meta refuses.

Before this works you need, from developers.facebook.com:
  WHATSAPP_PHONE_NUMBER_ID   the "From" number's id (not the number)
  WHATSAPP_ACCESS_TOKEN      a temporary or permanent token
and, for real buyers who never messaged you first:
  WHATSAPP_TEMPLATE_NAME     an approved Utility template with an image header
"""

from __future__ import annotations

import sys

import httpx

from app.config import settings
from app.services import qr, whatsapp

HINTS = {
    131030: (
        "That number is not in your test list.\n"
        "  * While you use Meta's test number you may only message numbers you added\n"
        "    under WhatsApp > API Setup > 'To'. Add it and verify the code."
    ),
    131026: (
        "The message could not be delivered.\n"
        "  * The number may not have WhatsApp, or it is outside the 24-hour window\n"
        "    and you have no approved template. Set WHATSAPP_TEMPLATE_NAME."
    ),
    131047: (
        "Outside the 24-hour window.\n"
        "  * A plain message is only allowed within 24 hours of the buyer writing to you.\n"
        "  * For real buyers set WHATSAPP_TEMPLATE_NAME to an approved Utility template."
    ),
    190: (
        "The access token is invalid or has expired.\n"
        "  * Temporary tokens last 24 hours. Copy a fresh one, or make a permanent\n"
        "    System User token under Business Settings > Users > System Users."
    ),
    132001: (
        "That template name or language does not exist.\n"
        "  * Check WHATSAPP_TEMPLATE_NAME and WHATSAPP_TEMPLATE_LANG against\n"
        "    WhatsApp Manager > Message templates (the status must be Approved)."
    ),
    133010: "The phone number id is not registered. Finish the setup in WhatsApp > API Setup.",
}


def main(argv: list[str]) -> int:
    if not argv:
        print("Which number should get the test message?")
        print("  python -m app.check_whatsapp 9876543210")
        return 2

    to_number = whatsapp.to_wa_number(argv[0])
    mode = "template" if settings.whatsapp_template_name else "plain image (24-hour window)"

    print(f"API      : graph.facebook.com/{settings.whatsapp_api_version}")
    print(f"From id  : {settings.whatsapp_phone_number_id or '(empty)'}")
    print(f"Token    : {'set, ' + str(len(settings.whatsapp_access_token)) + ' characters' if settings.whatsapp_access_token else '(empty)'}")
    print(f"Mode     : {mode}")
    if settings.whatsapp_template_name:
        print(f"Template : {settings.whatsapp_template_name} ({settings.whatsapp_template_lang})")
    print(f"To       : +{to_number}")
    print()

    if not settings.whatsapp_enabled:
        print("WHATSAPP_PHONE_NUMBER_ID or WHATSAPP_ACCESS_TOKEN is empty in backend/.env.")
        print("Fill both in, then run this again.")
        return 1

    png = qr.ticket_png("TKT-TEST-TEST.0000000000000000", "TKT-TEST-TEST", 1)

    try:
        with httpx.Client(timeout=whatsapp.TIMEOUT_SECONDS) as client:
            print("Asking Meta whether your account may start conversations...")
            healthy, problems = whatsapp.account_health(client)
            if healthy:
                print("  allowed.")
            else:
                print("  BLOCKED. Meta will take your messages and not deliver them:")
                for problem in problems:
                    print(f"    * {problem}")
                print()
                print("  Until this is fixed, a message only arrives if the person wrote to")
                print(f"  your WhatsApp number in the last 24 hours. Sending anyway, so you")
                print("  can see for yourself.")
            print()

            print("Uploading the sample ticket picture...")
            media_id = whatsapp.upload_ticket_image(client, png, "ticket-test.png")
            print(f"  media id: {media_id}")

            print("Sending the message...")
            if settings.whatsapp_template_name:
                payload = {
                    "messaging_product": "whatsapp",
                    "to": to_number,
                    "type": "template",
                    "template": {
                        "name": settings.whatsapp_template_name,
                        "language": {"code": settings.whatsapp_template_lang},
                        "components": [
                            {
                                "type": "header",
                                "parameters": [{"type": "image", "image": {"id": media_id}}],
                            },
                            {
                                "type": "body",
                                "parameters": [
                                    {"type": "text", "text": "Test Buyer"},
                                    {"type": "text", "text": "Rs 500"},
                                    {"type": "text", "text": "TKT-TEST-TEST"},
                                    {"type": "text", "text": "1"},
                                    {"type": "text", "text": "test run"},
                                    {"type": "text", "text": settings.event_venue},
                                ],
                            },
                        ],
                    },
                }
            else:
                payload = {
                    "messaging_product": "whatsapp",
                    "to": to_number,
                    "type": "image",
                    "image": {
                        "id": media_id,
                        "caption": "Test from your ticket system. If you see this QR, tickets will reach your buyers.",
                    },
                }
            message_id, message_status = whatsapp.send_message(client, payload)
    except whatsapp.WhatsAppError as error:
        print(f"FAILED: {error}")
        code = _code_in(str(error))
        if code in HINTS:
            print(HINTS[code])
        return 1
    except Exception as error:  # noqa: BLE001 - show the reason, do not crash
        print(f"FAILED: {type(error).__name__}: {error}")
        print("Check your internet connection and WHATSAPP_API_VERSION.")
        return 1

    if message_status != "accepted":
        print()
        print(f"NOT DELIVERED. Meta took the message but held it (status: {message_status}).")
        print("It will probably never arrive. Fix the problems listed above first.")
        return 1

    print()
    print(f"Sent (message id {message_id}). Look at WhatsApp on +{to_number}.")
    if not healthy:
        print()
        print("Warning: your account is blocked for business-initiated messages, so this")
        print("will only arrive if that person wrote to you in the last 24 hours.")
    return 0


def _code_in(message: str) -> int:
    """Pull Meta's numeric code out of '[131030] ...'."""
    if message.count("[") and "]" in message:
        inside = message.split("[", 1)[1].split("]", 1)[0]
        if inside.isdigit():
            return int(inside)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
