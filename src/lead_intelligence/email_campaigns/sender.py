"""Explicitly configured outbound email delivery (Brevo HTTPS API or SMTP)."""

import os
import smtplib
import ssl
import time
import unicodedata
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Literal, Protocol

import httpx
from email_validator import EmailNotValidError, validate_email

MAX_SEND_BATCH_DEFAULT = 250
MAX_SEND_DELAY_SECONDS = 10.0
BREVO_SEND_URL = "https://api.brevo.com/v3/smtp/email"


def _sanitize_header(value: str) -> str:
    return " ".join(
        "".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in value).split()
    )


def _parse_bool(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _parse_allowed_senders(raw: str | None) -> frozenset[str]:
    if not raw:
        return frozenset()
    allowed: set[str] = set()
    for part in raw.split(","):
        candidate = part.strip()
        if not candidate:
            continue
        validated = validate_email(candidate, check_deliverability=False)
        allowed.add(validated.normalized.lower())
    return frozenset(allowed)


class EmailSendError(RuntimeError):
    """Raised when sending an individual email fails with a safe error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class SmtpConfig:
    enabled: bool = False
    host: str = ""
    port: int = 587
    security: Literal["starttls", "ssl"] = "starttls"
    username: str | None = None
    password: str | None = None
    brevo_api_key: str | None = None
    default_sender_email: str | None = None
    default_sender_name: str | None = None
    allowed_senders: frozenset[str] = frozenset()
    timeout_seconds: float = 20.0
    send_delay_seconds: float = 0.2
    max_batch_size: int = MAX_SEND_BATCH_DEFAULT
    provider_override: Literal["auto", "brevo", "smtp"] = "auto"

    @property
    def active_provider(self) -> Literal["brevo", "smtp"] | None:
        """Select Brevo HTTPS API (port 443) or SMTP without leaking secrets."""
        if not self.enabled:
            return None
        has_brevo = bool((self.brevo_api_key or "").strip())
        has_smtp = bool(self.host.strip())
        if self.provider_override == "brevo":
            return "brevo" if has_brevo else None
        if self.provider_override == "smtp":
            return "smtp" if has_smtp else None
        if has_brevo:
            return "brevo"
        if has_smtp:
            return "smtp"
        return None

    @property
    def is_ready(self) -> bool:
        return self.active_provider is not None

    def is_sender_allowed(self, sender_email: str) -> bool:
        if not self.allowed_senders:
            return True
        return sender_email.strip().lower() in self.allowed_senders

    @classmethod
    def load(cls) -> "SmtpConfig":
        enabled = _parse_bool(os.getenv("BLI_EMAIL_SENDING_ENABLED"))
        raw_provider = os.getenv("EMAIL_PROVIDER", "auto").strip().lower() or "auto"
        if raw_provider not in {"auto", "brevo", "smtp"}:
            raise ValueError("EMAIL_PROVIDER must be 'auto', 'brevo', or 'smtp'")
        provider_override: Literal["auto", "brevo", "smtp"] = (
            "brevo"
            if raw_provider == "brevo"
            else "smtp"
            if raw_provider == "smtp"
            else "auto"
        )

        brevo_api_key = os.getenv("BREVO_API_KEY", "").strip() or None
        host = os.getenv("SMTP_HOST", "").strip()
        raw_port = os.getenv("SMTP_PORT", "587").strip()
        try:
            port = int(raw_port) if raw_port else 587
        except ValueError as exc:
            raise ValueError("SMTP_PORT must be an integer") from exc
        if not 1 <= port <= 65535:
            raise ValueError("SMTP_PORT must be between 1 and 65535")

        raw_security = os.getenv("SMTP_SECURITY", "starttls").strip().lower()
        if raw_security not in {"starttls", "ssl"}:
            raise ValueError("SMTP_SECURITY must be 'starttls' or 'ssl'")
        security: Literal["starttls", "ssl"] = (
            "ssl" if raw_security == "ssl" else "starttls"
        )

        username = os.getenv("SMTP_USERNAME", "").strip() or None
        password = os.getenv("SMTP_PASSWORD", "") or None

        raw_default_email = os.getenv("SMTP_DEFAULT_FROM_EMAIL", "").strip()
        default_sender_email: str | None = None
        if raw_default_email:
            default_sender_email = validate_email(
                raw_default_email, check_deliverability=False
            ).normalized

        default_sender_name = (
            _sanitize_header(os.getenv("SMTP_DEFAULT_FROM_NAME", "").strip()) or None
        )
        allowed_senders = _parse_allowed_senders(os.getenv("SMTP_ALLOWED_SENDERS"))

        try:
            timeout_seconds = float(os.getenv("SMTP_TIMEOUT_SECONDS", "20"))
        except ValueError as exc:
            raise ValueError("SMTP_TIMEOUT_SECONDS must be a number") from exc
        timeout_seconds = max(1.0, min(timeout_seconds, 120.0))

        try:
            send_delay_seconds = float(os.getenv("SMTP_SEND_DELAY_SECONDS", "0.2"))
        except ValueError as exc:
            raise ValueError("SMTP_SEND_DELAY_SECONDS must be a number") from exc
        send_delay_seconds = max(0.0, min(send_delay_seconds, MAX_SEND_DELAY_SECONDS))

        try:
            max_batch_size = int(
                os.getenv("SMTP_MAX_BATCH_SIZE", str(MAX_SEND_BATCH_DEFAULT))
            )
        except ValueError as exc:
            raise ValueError("SMTP_MAX_BATCH_SIZE must be an integer") from exc
        max_batch_size = max(1, min(max_batch_size, 1000))

        return cls(
            enabled=enabled,
            host=host,
            port=port,
            security=security,
            username=username,
            password=password,
            brevo_api_key=brevo_api_key,
            default_sender_email=default_sender_email,
            default_sender_name=default_sender_name,
            allowed_senders=allowed_senders,
            timeout_seconds=timeout_seconds,
            send_delay_seconds=send_delay_seconds,
            max_batch_size=max_batch_size,
            provider_override=provider_override,
        )


@dataclass(frozen=True, slots=True)
class OutboundEmail:
    sender_email: str
    recipient_email: str
    subject: str
    body_text: str
    sender_name: str | None = None
    reply_to_email: str | None = None


class EmailSenderProtocol(Protocol):
    def send_batch(
        self, payloads: list[OutboundEmail]
    ) -> list[tuple[bool, str | None, str | None]]: ...

    def send_one(
        self, payload: OutboundEmail
    ) -> tuple[bool, str | None, str | None]: ...


def _validate_addresses(
    payload: OutboundEmail,
) -> tuple[str, str, str | None, str]:
    try:
        sender = validate_email(
            payload.sender_email.strip(), check_deliverability=False
        ).normalized
        recipient = validate_email(
            payload.recipient_email.strip(), check_deliverability=False
        ).normalized
    except EmailNotValidError as exc:
        raise EmailSendError(
            "invalid_email", "Invalid sender or recipient email"
        ) from exc

    reply_to: str | None = None
    if payload.reply_to_email and payload.reply_to_email.strip():
        try:
            reply_to = validate_email(
                payload.reply_to_email.strip(), check_deliverability=False
            ).normalized
        except EmailNotValidError as exc:
            raise EmailSendError("invalid_reply_to", "Invalid reply-to email") from exc

    subject = _sanitize_header(payload.subject)
    if not subject or len(subject) > 998:
        raise EmailSendError("invalid_subject", "Subject must be 1-998 characters")
    return sender, recipient, reply_to, subject


def build_email_message(payload: OutboundEmail) -> EmailMessage:
    """Build a sanitized plain-text RFC 5322 email for a single recipient."""
    sender, recipient, reply_to, subject = _validate_addresses(payload)

    message = EmailMessage()
    sender_name = _sanitize_header(payload.sender_name or "")
    message["From"] = formataddr((sender_name, sender)) if sender_name else sender
    message["To"] = recipient
    if reply_to:
        message["Reply-To"] = reply_to
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    domain = sender.rsplit("@", 1)[-1]
    message["Message-ID"] = make_msgid(domain=domain)
    message.set_content(payload.body_text, charset="utf-8")
    return message


class BrevoEmailSender:
    """Send individual plain-text emails over Brevo HTTPS API (port 443)."""

    def __init__(
        self,
        config: SmtpConfig,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self.config = config
        self._client = client

    def _build_body(self, payload: OutboundEmail) -> dict[str, object]:
        sender, recipient, reply_to, subject = _validate_addresses(payload)
        sender_obj: dict[str, str] = {"email": sender}
        sender_name = _sanitize_header(payload.sender_name or "")
        if sender_name:
            sender_obj["name"] = sender_name
        body: dict[str, object] = {
            "sender": sender_obj,
            "to": [{"email": recipient}],
            "subject": subject,
            "textContent": payload.body_text,
        }
        if reply_to:
            body["replyTo"] = {"email": reply_to}
        return body

    def send_batch(
        self, payloads: list[OutboundEmail]
    ) -> list[tuple[bool, str | None, str | None]]:
        api_key = (self.config.brevo_api_key or "").strip()
        if not self.config.enabled or not api_key:
            raise EmailSendError(
                "delivery_disabled", "Outbound email delivery is disabled"
            )
        if not payloads:
            return []

        headers = {
            "api-key": api_key,
            "accept": "application/json",
            "content-type": "application/json",
        }
        results: list[tuple[bool, str | None, str | None]] = []
        owns_client = self._client is None
        client = self._client or httpx.Client(timeout=self.config.timeout_seconds)
        try:
            for index, payload in enumerate(payloads):
                if not self.config.is_sender_allowed(payload.sender_email):
                    results.append((False, None, "sender_not_allowed"))
                    continue
                try:
                    body = self._build_body(payload)
                except EmailSendError as exc:
                    results.append((False, None, exc.code))
                    continue

                try:
                    response = client.post(BREVO_SEND_URL, headers=headers, json=body)
                except httpx.TimeoutException:
                    results.append((False, None, "brevo_timeout"))
                except httpx.HTTPError:
                    results.append((False, None, "brevo_connection_failed"))
                else:
                    if response.status_code in {200, 201, 202}:
                        message_id: str | None = None
                        try:
                            data = response.json()
                            if isinstance(data, dict) and isinstance(
                                data.get("messageId"), str
                            ):
                                message_id = data["messageId"][:256]
                        except ValueError:
                            message_id = None
                        results.append((True, message_id, None))
                    elif response.status_code in {401, 403}:
                        results.append((False, None, "brevo_auth_failed"))
                    elif response.status_code == 429:
                        results.append((False, None, "brevo_rate_limited"))
                    elif response.status_code == 400:
                        results.append((False, None, "brevo_invalid_request"))
                    else:
                        results.append((False, None, "brevo_send_failed"))

                if self.config.send_delay_seconds > 0 and index < len(payloads) - 1:
                    time.sleep(self.config.send_delay_seconds)
        finally:
            if owns_client:
                client.close()
        return results

    def send_one(self, payload: OutboundEmail) -> tuple[bool, str | None, str | None]:
        return self.send_batch([payload])[0]


class SmtpEmailSender:
    """Send individual plain-text emails over verified TLS SMTP."""

    def __init__(self, config: SmtpConfig) -> None:
        self.config = config

    def _open_client(self) -> smtplib.SMTP:
        context = ssl.create_default_context()
        if self.config.security == "ssl":
            client: smtplib.SMTP = smtplib.SMTP_SSL(
                self.config.host,
                self.config.port,
                timeout=self.config.timeout_seconds,
                context=context,
            )
        else:
            client = smtplib.SMTP(
                self.config.host,
                self.config.port,
                timeout=self.config.timeout_seconds,
            )
            client.ehlo()
            client.starttls(context=context)
            client.ehlo()
        if self.config.username and self.config.password is not None:
            client.login(self.config.username, self.config.password)
        return client

    def send_batch(
        self, payloads: list[OutboundEmail]
    ) -> list[tuple[bool, str | None, str | None]]:
        """Send each message individually; return (ok, message_id, error_code)."""
        if not self.config.enabled or not self.config.host.strip():
            raise EmailSendError(
                "delivery_disabled", "Outbound email delivery is disabled"
            )
        if not payloads:
            return []

        results: list[tuple[bool, str | None, str | None]] = []
        client: smtplib.SMTP | None = None
        try:
            try:
                client = self._open_client()
            except smtplib.SMTPAuthenticationError:
                return [(False, None, "smtp_auth_failed") for _ in payloads]
            except TimeoutError:
                return [(False, None, "smtp_timeout") for _ in payloads]
            except (OSError, smtplib.SMTPException, ssl.SSLError):
                return [(False, None, "smtp_connection_failed") for _ in payloads]

            for index, payload in enumerate(payloads):
                if not self.config.is_sender_allowed(payload.sender_email):
                    results.append((False, None, "sender_not_allowed"))
                    continue
                try:
                    message = build_email_message(payload)
                except EmailSendError as exc:
                    results.append((False, None, exc.code))
                    continue

                message_id = str(message["Message-ID"])
                try:
                    refused = client.send_message(message)
                    if refused:
                        results.append((False, None, "smtp_recipient_refused"))
                    else:
                        results.append((True, message_id, None))
                except smtplib.SMTPRecipientsRefused:
                    results.append((False, None, "smtp_recipient_refused"))
                except smtplib.SMTPSenderRefused:
                    results.append((False, None, "smtp_sender_refused"))
                except TimeoutError:
                    results.append((False, None, "smtp_timeout"))
                except (OSError, smtplib.SMTPException):
                    results.append((False, None, "smtp_send_failed"))

                if self.config.send_delay_seconds > 0 and index < len(payloads) - 1:
                    time.sleep(self.config.send_delay_seconds)
        finally:
            if client is not None:
                try:
                    client.quit()
                except (OSError, smtplib.SMTPException):
                    client.close()
        return results

    def send_one(self, payload: OutboundEmail) -> tuple[bool, str | None, str | None]:
        return self.send_batch([payload])[0]


def create_email_sender(config: SmtpConfig) -> EmailSenderProtocol:
    """Return the active sender implementation (Brevo HTTPS API or SMTP)."""
    if config.active_provider == "brevo":
        return BrevoEmailSender(config)
    return SmtpEmailSender(config)
