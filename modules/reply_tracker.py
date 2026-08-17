"""
Reply and bounce detection over IMAP.

This is what makes follow-ups safe. Nudging somebody who already wrote back is worse
than never following up at all, and a Kanban board nobody updates by hand is just
decoration. Scanning the inbox closes both gaps: replies move a lead forward on their
own, and bounces retire an address instead of being silently re-sent to.

Only headers are fetched for ordinary mail — the scan reads who wrote to you and when,
not what they said. Full bodies are pulled only for bounce notifications, where the
failed recipient is buried in the message text.
"""
import datetime
import email
import email.utils
import imaplib
import logging
import re

logger = logging.getLogger(__name__)

# Senders that indicate a delivery failure rather than a human reply.
_BOUNCE_SENDERS = ("mailer-daemon", "postmaster", "mail delivery", "no-reply@", "noreply@")

# Subjects that mean the same thing, for servers that bounce from an odd address.
_BOUNCE_SUBJECTS = (
    "undeliverable", "delivery status notification", "returned mail",
    "delivery failure", "mail delivery failed", "failure notice",
    "undelivered mail returned",
)

_ADDR_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")


class ReplyTracker:
    """Scans the mailbox for replies to outreach, and for bounces."""

    def __init__(self, email_address, password, imap_server="imap.gmail.com", imap_port=993,
                 progress_callback=None):
        self.email_address = email_address
        self.password = password
        self.imap_server = imap_server
        self.imap_port = imap_port
        self.progress_callback = progress_callback

    def _log(self, message):
        logger.info(message)
        if self.progress_callback:
            self.progress_callback(message)

    @staticmethod
    def _address_of(raw_from):
        """Pull the bare address out of a From header."""
        if not raw_from:
            return ""
        _, address = email.utils.parseaddr(raw_from)
        return (address or "").strip().lower()

    @staticmethod
    def _decode_header(raw):
        """Decode an RFC 2047 header into plain text."""
        if not raw:
            return ""
        try:
            parts = email.header.decode_header(raw)
            out = []
            for text, charset in parts:
                if isinstance(text, bytes):
                    out.append(text.decode(charset or "utf-8", "replace"))
                else:
                    out.append(text)
            return "".join(out)
        except Exception:
            return str(raw)

    @classmethod
    def _is_bounce(cls, sender, subject):
        lowered_sender = (sender or "").lower()
        lowered_subject = (subject or "").lower()
        if any(marker in lowered_sender for marker in _BOUNCE_SENDERS):
            return True
        return any(marker in lowered_subject for marker in _BOUNCE_SUBJECTS)

    def scan(self, outstanding, since_days=45, folder="INBOX"):
        """Look for replies and bounces from a set of addresses we are awaiting.

        `outstanding` is the set of recipient addresses still unanswered. Returns
        {"replies": {address: timestamp}, "bounces": {address: reason}}.
        """
        result = {"replies": {}, "bounces": {}}
        outstanding = {address.strip().lower() for address in outstanding if address}
        if not outstanding:
            return result

        if not (self.email_address and self.password):
            self._log("No mailbox credentials configured, so replies cannot be checked.")
            return result

        since = (datetime.date.today() - datetime.timedelta(days=since_days)).strftime("%d-%b-%Y")

        mail = None
        try:
            mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
            mail.login(self.email_address, self.password)
            mail.select(folder, readonly=True)

            # Ask the server "is there mail from this person?" once per contact, rather
            # than pulling every recent message down and inspecting it here. A busy
            # inbox holds thousands of messages; header-by-header scanning took minutes,
            # while a server-side SEARCH per address takes milliseconds.
            self._log(f"Checking {len(outstanding)} contacts for replies...")

            for address in sorted(outstanding):
                status, data = mail.search(None, "SINCE", since, "FROM", f'"{address}"')
                if status != "OK" or not data or not data[0]:
                    continue

                message_ids = data[0].split()
                _, _, date_header = self._fetch_headers(mail, message_ids[0])
                result["replies"][address] = self._parse_date(date_header)

            # Bounces come from a handful of well-known senders, so one search finds
            # them all and only those bodies get read.
            for marker in ("mailer-daemon", "postmaster"):
                status, data = mail.search(None, "SINCE", since, "FROM", f'"{marker}"')
                if status != "OK" or not data or not data[0]:
                    continue
                for message_id in data[0].split():
                    failed = self._failed_recipient(mail, message_id, outstanding)
                    if failed and failed not in result["replies"]:
                        _, subject, _ = self._fetch_headers(mail, message_id)
                        result["bounces"][failed] = subject or "Delivery failed"

            self._log(
                f"Found {len(result['replies'])} reply(ies) and {len(result['bounces'])} bounce(s)."
            )
            return result

        except imaplib.IMAP4.error as exc:
            self._log(f"Could not check the mailbox (an App Password is required): {exc}")
            return result
        except Exception as exc:
            logger.error(f"Reply scan failed: {exc}")
            self._log(f"Could not check the mailbox: {exc}")
            return result
        finally:
            if mail is not None:
                try:
                    mail.logout()
                except Exception:
                    pass

    def _fetch_headers(self, mail, message_id):
        """Fetch just the headers we need — never the body of ordinary mail."""
        try:
            status, data = mail.fetch(message_id, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            if status != "OK" or not data or not isinstance(data[0], tuple):
                return "", "", ""
            headers = email.message_from_bytes(data[0][1])
            return (
                self._address_of(headers.get("From", "")),
                self._decode_header(headers.get("Subject", "")),
                headers.get("Date", ""),
            )
        except Exception as exc:
            logger.debug(f"Could not read headers for message {message_id}: {exc}")
            return "", "", ""

    def _failed_recipient(self, mail, message_id, outstanding):
        """Find which of our recipients a bounce notification refers to."""
        try:
            status, data = mail.fetch(message_id, "(BODY.PEEK[])")
            if status != "OK" or not data or not isinstance(data[0], tuple):
                return None
            raw = data[0][1].decode("utf-8", "replace")
            for candidate in {addr.lower() for addr in _ADDR_RE.findall(raw)}:
                if candidate in outstanding:
                    return candidate
        except Exception as exc:
            logger.debug(f"Could not read bounce body for {message_id}: {exc}")
        return None

    @staticmethod
    def _parse_date(date_header):
        """Normalise a Date header to the app's timestamp format."""
        try:
            parsed = email.utils.parsedate_to_datetime(date_header)
            if parsed is not None:
                if parsed.tzinfo is not None:
                    parsed = parsed.astimezone().replace(tzinfo=None)
                return parsed.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
        return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
