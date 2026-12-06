import re
from html import unescape
from cryptography.fernet import Fernet
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from app.config import settings
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
import base64
from email.message import EmailMessage

GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]

def get_fernet() -> Fernet:
    if not settings.google_token_encryption_key:
        raise RuntimeError("Gmail token encryption key is not configured.")

    return Fernet(settings.google_token_encryption_key.encode())


def create_oauth_flow(
    state: str | None = None,
    code_verifier: str | None = None,
) -> Flow:
    if not settings.google_client_id or not settings.google_client_secret:
        raise RuntimeError("Google OAuth credentials are not configured.")

    client_config = {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [settings.google_redirect_uri],
        }
    }

    flow = Flow.from_client_config(
        client_config,
        scopes=GMAIL_SCOPES,
        state=state,
        code_verifier=code_verifier,
    )
    flow.redirect_uri = settings.google_redirect_uri
    return flow

def generate_authorization_url(state: str, code_verifier: str) -> str:
    flow = create_oauth_flow(
        state=state,
        code_verifier=code_verifier,
    )

    authorization_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent select_account",
    )

    return authorization_url

def exchange_authorization_code(
    authorization_code: str,
    state: str,
    code_verifier: str,
) -> dict:
    flow = create_oauth_flow(
        state=state,
        code_verifier=code_verifier,
    )

    flow.fetch_token(code=authorization_code)

    credentials = flow.credentials

    if not credentials.refresh_token:
        raise RuntimeError(
            "Google did not return a refresh token. "
            "Revoke the existing TalentOrbit app permission "
            "from your Google Account and reconnect."
        )

    gmail_service = build(
        "gmail",
        "v1",
        credentials=credentials,
        cache_discovery=False,
    )

    profile = gmail_service.users().getProfile(userId="me").execute()

    return {
        "gmail_address": profile["emailAddress"],
        "refresh_token": credentials.refresh_token,
        "scopes": credentials.scopes or GMAIL_SCOPES,
    }

def encrypt_refresh_token(refresh_token: str) -> str:
    return get_fernet().encrypt(
        refresh_token.encode()
    ).decode()


def decrypt_refresh_token(encrypted_token: str) -> str:
    return get_fernet().decrypt(
        encrypted_token.encode()
    ).decode()


def build_authenticated_gmail_service(encrypted_refresh_token: str):
    """Build an authenticated Gmail API client using a stored refresh token."""

    refresh_token = decrypt_refresh_token(encrypted_refresh_token)

    credentials = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        scopes=GMAIL_SCOPES,
    )

    credentials.refresh(Request())

    return build(
        "gmail",
        "v1",
        credentials=credentials,
        cache_discovery=False,
    )


def list_resume_messages(
    gmail_service,
    page_token: str | None = None,
    max_results: int = 50,
) -> dict:
    """List inbox messages containing PDF or DOCX attachments."""

    response = (
        gmail_service.users()
        .messages()
        .list(
            userId="me",
            q="in:inbox has:attachment {filename:pdf filename:docx}",
            maxResults=max_results,
            pageToken=page_token,
        )
        .execute()
    )

    return response


def list_inbox_messages(
    gmail_service,
    page_token: str | None = None,
    max_results: int = 500,
    after_timestamp: int | None = None,
) -> dict:
    """List inbox messages with attachments after an optional Unix timestamp."""

    query = "in:inbox has:attachment"
    if after_timestamp is not None:
        query += f" after:{int(after_timestamp)}"

    return (
        gmail_service.users()
        .messages()
        .list(
            userId="me",
            q=query,
            maxResults=max_results,
            pageToken=page_token,
        )
        .execute()
    )

def get_message_metadata(gmail_service, message_id: str) -> dict:
    """Retrieve basic metadata for a Gmail message."""

    message = (
        gmail_service.users()
        .messages()
        .get(
            userId="me",
            id=message_id,
            format="metadata",
            metadataHeaders=["From", "Subject", "Date"],
        )
        .execute()
    )

    headers = message.get("payload", {}).get("headers", [])

    header_values = {
        header["name"].lower(): header["value"]
        for header in headers
    }

    return {
        "gmail_message_id": message["id"],
        "sender": header_values.get("from"),
        "subject": header_values.get("subject"),
        "received_at": message.get("internalDate"),
        "thread_id": message.get("threadId"),
    }


def get_message_full(gmail_service, message_id: str) -> dict:
    """Retrieve the complete Gmail message, including MIME parts."""

    return (
        gmail_service.users()
        .messages()
        .get(
            userId="me",
            id=message_id,
            format="full",
        )
        .execute()
    )

def extract_email_body(gmail_message: dict) -> str:
    """Extract readable email content, preferring plain text over HTML."""

    plain_text_parts = []
    html_parts = []

    def inspect_parts(part: dict) -> None:
        mime_type = part.get("mimeType", "").lower()
        filename = part.get("filename", "").strip()
        body = part.get("body", {})

        # Ignore file attachments.
        if not filename:
            encoded_data = body.get("data")

            if encoded_data and mime_type in {"text/plain", "text/html"}:
                try:
                    decoded = base64.urlsafe_b64decode(
                        encoded_data + "=" * (-len(encoded_data) % 4)
                    ).decode("utf-8", errors="replace")

                    if mime_type == "text/plain":
                        plain_text_parts.append(decoded)
                    else:
                        html_parts.append(decoded)

                except Exception:
                    pass

        # Inspect nested MIME parts.
        for nested_part in part.get("parts", []):
            inspect_parts(nested_part)

    payload = gmail_message.get("payload", {})
    inspect_parts(payload)

    # Prefer plain text whenever available.
    if plain_text_parts:
        return "\n".join(plain_text_parts).strip()

    # Fall back to HTML when plain text is unavailable.
    if html_parts:
        html_content = "\n".join(html_parts)
        readable_text = re.sub(r"<[^>]+>", " ", html_content)
        readable_text = unescape(readable_text)
        return re.sub(r"\s+", " ", readable_text).strip()

    return ""

def get_attachment_data(
    gmail_service,
    message_id: str,
    attachment_id: str,
) -> bytes:
    """Download and decode a Gmail attachment."""

    attachment = (
        gmail_service.users()
        .messages()
        .attachments()
        .get(
            userId="me",
            messageId=message_id,
            id=attachment_id,
        )
        .execute()
    )

    encoded_data = attachment.get("data")

    if not encoded_data:
        raise ValueError("Gmail attachment contains no data.")

    return base64.urlsafe_b64decode(encoded_data + "=" * (-len(encoded_data) % 4))

def decode_inline_attachment_data(encoded_data: str) -> bytes:
    """Decode attachment data already included in a Gmail message."""

    if not encoded_data:
        raise ValueError("Inline attachment contains no data.")

    try:
        return base64.urlsafe_b64decode(
            encoded_data + "=" * (-len(encoded_data) % 4)
        )
    except Exception as error:
        raise ValueError("Unable to decode inline attachment data.") from error


def download_resume_attachment(
    gmail_service,
    gmail_message_id: str,
    attachment: dict,
) -> bytes:
    """Download resume data using either Gmail attachment ID or inline data."""

    attachment_id = attachment.get("attachment_id")
    inline_data = attachment.get("inline_data")

    if attachment_id:
        return get_attachment_data(
            gmail_service,
            gmail_message_id,
            attachment_id,
        )

    if inline_data:
        return decode_inline_attachment_data(inline_data)

    raise ValueError("Resume attachment has neither an attachment ID nor inline data.")

def find_all_attachments(gmail_message: dict) -> list[dict]:
    """Return all named MIME attachments, including unsupported file types."""
    attachments = []

    def visit(part: dict) -> None:
        filename = part.get("filename") or ""
        body = part.get("body") or {}

        if filename.strip():
            attachments.append(
                {
                    "filename": filename,
                    "mime_type": part.get("mimeType") or "",
                    "attachment_id": body.get("attachmentId"),
                    "size": body.get("size", 0),
                    "inline_data": body.get("data"),
                }
            )

        for child in part.get("parts") or []:
            visit(child)

    payload = gmail_message.get("payload") or {}
    visit(payload)
    return attachments


def find_resume_attachments(gmail_message: dict) -> list[dict]:
    """Find PDF and DOCX attachments, including nested MIME parts."""

    supported_types = {
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }

    attachments = []

    def inspect_parts(parts: list[dict]) -> None:
        for part in parts:
            filename = part.get("filename", "").strip()
            mime_type = part.get("mimeType", "").lower()
            body = part.get("body", {})

            if filename:
                extension = "." + filename.lower().rsplit(".", 1)[-1]
                expected_mime = supported_types.get(extension)

                if (
                    expected_mime
                    and mime_type == expected_mime
                    and (body.get("attachmentId") or body.get("data"))
                ):
                    attachments.append({
                        "filename": filename,
                        "mime_type": mime_type,
                        "attachment_id": body.get("attachmentId"),
                        "size": body.get("size", 0),
                        "inline_data": body.get("data"),
                    })

            nested_parts = part.get("parts", [])

            if nested_parts:
                inspect_parts(nested_parts)

    payload = gmail_message.get("payload", {})

    # Inspect the top-level payload as well as nested MIME parts.
    inspect_parts([payload])

    return attachments

def send_email(
    gmail_service,
    recipient: str,
    subject: str,
    body: str,
) -> dict:
    """Send a plain-text email through the connected Gmail account."""

    if not recipient or not recipient.strip():
        raise ValueError("Email recipient is required.")

    if not subject or not subject.strip():
        raise ValueError("Email subject is required.")

    if not body or not body.strip():
        raise ValueError("Email body is required.")

    message = EmailMessage()
    message["To"] = recipient.strip()
    message["Subject"] = subject.strip()
    message.set_content(body)

    encoded_message = base64.urlsafe_b64encode(
        message.as_bytes()
    ).decode("ascii").rstrip("=")

    return (
        gmail_service.users()
        .messages()
        .send(
            userId="me",
            body={"raw": encoded_message},
        )
        .execute()
    )
