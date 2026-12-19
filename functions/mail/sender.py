"""Sends one plain-text email, with optional attachments, through the SMTP provider."""

import mimetypes
import smtplib
from email.message import EmailMessage
from email.utils import formataddr

from core.config import HOTEL_NAME
from mail import config


def send(to: str, subject: str, text: str, attachments: list[tuple[str, bytes]] | None = None) -> None:
    """Sends the email; skips it when mail is not configured (local runs and tests have no secrets)."""
    if not config.SMTP_LOGIN.value or not config.SMTP_PASSWORD.value:
        print("mail is not configured: email skipped")
        return

    message = EmailMessage()
    message["From"] = formataddr((HOTEL_NAME, config.MAIL_FROM))
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text)
    for filename, data in attachments or []:
        maintype, subtype = (mimetypes.guess_type(filename)[0] or "application/octet-stream").split("/")
        message.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)

    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=config.SMTP_TIMEOUT_SECONDS) as smtp:
        smtp.starttls()
        smtp.login(config.SMTP_LOGIN.value, config.SMTP_PASSWORD.value)
        smtp.send_message(message)
