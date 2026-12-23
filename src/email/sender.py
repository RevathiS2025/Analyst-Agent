"""Task 5.1: send one email through the Gmail API.

An email counts as sent (OK) only when Gmail returns a message id. Anything else is ERROR.
With TEST_INBOX set, every email goes to that inbox only, and says who it was meant for.
"""
import base64
import re
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape
from pathlib import Path

import google_auth_httplib2
import httplib2
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"  # send only: it cannot read any mail
DOCX = "vnd.openxmlformats-officedocument.wordprocessingml.document"
TIMEOUT_SECONDS = 30


def _gmail_service(cfg):
    creds = Credentials(token=None, refresh_token=cfg.google_refresh_token, client_id=cfg.google_client_id,
                        client_secret=cfg.google_client_secret, token_uri="https://oauth2.googleapis.com/token",
                        scopes=[SEND_SCOPE])
    http = google_auth_httplib2.AuthorizedHttp(creds, http=httplib2.Http(timeout=TIMEOUT_SECONDS))
    return build("gmail", "v1", http=http, cache_discovery=False)


def build_message(cfg, to, cc, subject, html, text, attachment=None):
    """The MIME message. Returns (message, actual_to) so callers can see where it really goes."""
    if cfg.test_inbox:
        intended = f"intended for {', '.join(to)}" + (f"; cc {', '.join(cc)}" if cc else "")
        subject = f"[TEST - {intended}] {subject}"
        banner = f"TEST MODE: this email was {intended}. It was sent only to {cfg.test_inbox}."
        text = banner + "\n\n" + text
        bar = f'<div style="background:#fff3cd;padding:8px;font:13px Arial;">{escape(banner)}</div>'
        html = re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + bar, html, count=1)
        to, cc = [cfg.test_inbox], []

    msg = MIMEMultipart("mixed")
    msg["From"], msg["To"], msg["Subject"] = cfg.email_from, ", ".join(to), subject
    if cc:
        msg["Cc"] = ", ".join(cc)
    body = MIMEMultipart("alternative")
    body.attach(MIMEText(text, "plain", "utf-8"))
    body.attach(MIMEText(html, "html", "utf-8"))
    msg.attach(body)
    if attachment:
        path = Path(attachment)
        part = MIMEApplication(path.read_bytes(), _subtype=DOCX)
        part.add_header("Content-Disposition", "attachment", filename=path.name)
        msg.attach(part)
    return msg, to + cc


def send_email(cfg, to, cc, subject, html, text, attachment=None, service=None):
    """Returns (status, gmail_message_id, error_message). Never raises for a send problem."""
    try:
        msg, _ = build_message(cfg, to, cc, subject, html, text, attachment)
        service = service or _gmail_service(cfg)
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        reply = service.users().messages().send(userId="me", body={"raw": raw}).execute()
        msg_id = (reply or {}).get("id")
        if not msg_id:
            return "ERROR", None, "Gmail did not return a message id"
        return "OK", msg_id, None
    except Exception as e:  # network, auth, bad address, anything: the caller logs it and carries on
        return "ERROR", None, f"{type(e).__name__}: {e}"
