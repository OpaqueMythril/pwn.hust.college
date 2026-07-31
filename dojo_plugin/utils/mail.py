import smtplib
from email.message import EmailMessage
from email.utils import formatdate, formataddr
from logging import getLogger

from ..config import (MAIL_SERVER, MAIL_PORT, MAIL_USE_TLS,
                       MAIL_USERNAME, MAIL_PASSWORD, MAILFROM_ADDR,
                       MAIL_USEAUTH)

logger = getLogger(__name__)


def send_email(to_address, subject, body):
    """Send email via SMTP.

    Reads SMTP configuration from ``dojo_plugin.config``.  Gracefully
    degrades if configuration is missing: logs a debug message and
    returns ``False``.  On send failure, logs the error and returns
    ``False``.

    Returns:
        ``True`` if the email was sent successfully, ``False`` otherwise.
    """
    if not MAIL_SERVER:
        logger.debug("MAIL_SERVER is not set, skipping email")
        return False

    mailfrom = MAILFROM_ADDR or MAIL_USERNAME
    if not mailfrom:
        logger.warning("MAILFROM_ADDR and MAIL_USERNAME are not set, skipping email")
        return False

    msg = EmailMessage()
    msg["Date"] = formatdate()
    msg["From"] = formataddr(("pwn.hust.college", mailfrom))
    msg["To"] = to_address
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        with smtplib.SMTP(MAIL_SERVER, MAIL_PORT, timeout=10) as smtp:
            if MAIL_USE_TLS:
                smtp.starttls()
            if MAIL_USEAUTH:
                smtp.login(MAIL_USERNAME, MAIL_PASSWORD)
            smtp.send_message(msg)
        logger.info("Email sent to %s: %s", to_address, subject)
        return True
    except smtplib.SMTPException as exc:
        logger.error("Failed to send email to %s: %s", to_address, exc)
        return False
    except OSError as exc:
        logger.error("Network error sending email to %s: %s", to_address, exc)
        return False
