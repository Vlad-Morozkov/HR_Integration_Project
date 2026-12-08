"""SMTP adapter for sending the existing HTML notification emails."""
from email.message import EmailMessage
import logging
import os
import smtplib

def send_email(
    to_email: str,
    subject: str,
    message: str
) -> bool:

    if "@" not in to_email:
        logging.warning("Invalid email. Skipping email.")
        return False

    gmail_address = os.getenv("GMAIL_ADDRESS")
    gmail_password = os.getenv("GMAIL_APP_PASSWORD")

    if not gmail_address or not gmail_password:
        logging.error("Gmail settings are missing.")
        return False

    email_message = EmailMessage()
    email_message["From"] = gmail_address
    email_message["To"] = to_email
    email_message["Subject"] = subject
    email_message.set_content(message, subtype="html")

    try:
        with smtplib.SMTP_SSL(
            "smtp.gmail.com",
            465,
            timeout=10
        ) as server:
            server.login(gmail_address, gmail_password)
            server.send_message(email_message)

        logging.info(f"Email successfully sent to {to_email}")
        return True

    except Exception:
        logging.exception("Gmail sending failed.")
        return False
