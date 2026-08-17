"""
Guessed-address verification.

Guessing {firstname}.{lastname}@domain always bounces at some rate, and bounces damage
the sender reputation that the mail you *do* want delivered depends on. This module
checks addresses before anything is sent, and learns which pattern a domain actually
accepts so later campaigns at the same company skip the guessing entirely.

Verification is an SMTP conversation that stops short of DATA — we ask the receiving
server whether it would accept the recipient, then disconnect without sending.
"""
import logging
import re
import smtplib
import socket

logger = logging.getLogger(__name__)

# Verification outcomes, in the order the UI should worry about them.
VALID = "valid"
INVALID = "invalid"
CATCH_ALL = "catch-all"
UNKNOWN = "unknown"

STATUS_ICONS = {
    VALID: "✅",
    INVALID: "❌",
    CATCH_ALL: "⚠️",
    UNKNOWN: "❔",
}

# The address patterns we try when learning a domain's convention.
COMMON_PATTERNS = [
    "{firstname}.{lastname}@{domain}",
    "{firstname}@{domain}",
    "{firstname_initial}{lastname}@{domain}",
    "{firstname}{lastname}@{domain}",
    "{firstname_initial}.{lastname}@{domain}",
    "{lastname}.{firstname}@{domain}",
    "{lastname}@{domain}",
]

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")


def _resolve_mx(domain):
    """Return MX hosts for a domain, best-effort.

    dnspython gives real MX records; without it we fall back to resolving the domain
    itself, which is correct often enough to be useful and never worse than not checking.
    """
    try:
        import dns.resolver  # type: ignore

        answers = dns.resolver.resolve(domain, "MX")
        hosts = sorted(
            ((record.preference, str(record.exchange).rstrip(".")) for record in answers),
            key=lambda item: item[0],
        )
        return [host for _, host in hosts]
    except ImportError:
        logger.info("dnspython not installed; falling back to A-record lookup for MX resolution.")
    except Exception as exc:
        logger.warning(f"MX lookup failed for {domain}: {exc}")
        return []

    try:
        socket.gethostbyname(domain)
        return [domain]
    except socket.error:
        return []


_PROBING_AVAILABLE = None


def smtp_probing_available(timeout=6):
    """Can we open outbound port 25 at all?

    Most residential ISPs and many cloud providers block outbound port 25 to curb spam.
    When that is the case every mailbox probe times out and returns 'unknown', which
    looks like the feature is broken rather than blocked. Checking once lets the UI say
    so plainly and fall back to domain-level validation, which still works.
    """
    global _PROBING_AVAILABLE
    if _PROBING_AVAILABLE is not None:
        return _PROBING_AVAILABLE

    try:
        with socket.create_connection(("aspmx.l.google.com", 25), timeout=timeout):
            _PROBING_AVAILABLE = True
    except (socket.error, OSError):
        logger.info("Outbound port 25 appears blocked; mailbox-level verification is unavailable.")
        _PROBING_AVAILABLE = False
    return _PROBING_AVAILABLE


class EmailVerifier:
    """Checks whether a mail server would accept a given recipient."""

    def __init__(self, probe_from="verify@example.com", timeout=10, progress_callback=None):
        # The MAIL FROM used for the probe. Never your real address — some servers
        # record probe attempts against the sender.
        self.probe_from = probe_from
        self.timeout = timeout
        self.progress_callback = progress_callback
        self._mx_cache = {}
        self._catch_all_cache = {}

    def _log(self, message):
        logger.info(message)
        if self.progress_callback:
            self.progress_callback(message)

    def _mx_for(self, domain):
        if domain not in self._mx_cache:
            self._mx_cache[domain] = _resolve_mx(domain)
        return self._mx_cache[domain]

    @staticmethod
    def is_well_formed(address):
        return bool(address and _EMAIL_RE.match(address.strip()))

    def _probe(self, address, mx_host):
        """Run one RCPT TO check. Returns (status, detail)."""
        try:
            with smtplib.SMTP(mx_host, 25, timeout=self.timeout) as server:
                server.ehlo_or_helo_if_needed()
                server.mail(self.probe_from)
                code, message = server.rcpt(address)
                detail = message.decode("utf-8", "replace") if isinstance(message, bytes) else str(message)

                if code in (250, 251):
                    return VALID, detail
                if code in (550, 551, 553, 554):
                    return INVALID, detail
                # 450/451/452 and friends are greylisting or throttling, not a verdict.
                return UNKNOWN, detail
        except (smtplib.SMTPException, socket.error, OSError) as exc:
            return UNKNOWN, str(exc)

    def _is_catch_all(self, domain, mx_host):
        """Domains that accept everything can't confirm anything — detect them once."""
        if domain in self._catch_all_cache:
            return self._catch_all_cache[domain]

        probe = f"almost-certainly-not-a-real-mailbox-9f2b1a@{domain}"
        status, _ = self._probe(probe, mx_host)
        result = status == VALID
        self._catch_all_cache[domain] = result
        if result:
            self._log(f"{domain} accepts all recipients — addresses there cannot be verified.")
        return result

    def verify(self, address):
        """Classify a single address as valid / invalid / catch-all / unknown."""
        address = (address or "").strip()
        if not self.is_well_formed(address):
            return {"email": address, "status": INVALID, "detail": "Malformed address"}

        domain = address.rsplit("@", 1)[1].lower()
        mx_hosts = self._mx_for(domain)
        if not mx_hosts:
            return {"email": address, "status": INVALID, "detail": f"No mail server found for {domain}"}

        if not smtp_probing_available():
            # The domain resolves and has a mail server, which is all we can establish
            # from here. Say that rather than implying the mailbox was checked.
            return {
                "email": address,
                "status": UNKNOWN,
                "detail": f"{domain} has a mail server, but this network blocks port 25 "
                          "so the mailbox itself could not be checked.",
            }

        mx_host = mx_hosts[0]

        if self._is_catch_all(domain, mx_host):
            return {"email": address, "status": CATCH_ALL, "detail": f"{domain} accepts all recipients"}

        status, detail = self._probe(address, mx_host)
        return {"email": address, "status": status, "detail": detail}

    def verify_many(self, addresses):
        """Verify a list of addresses, reusing MX and catch-all results per domain."""
        results = []
        for address in addresses:
            result = self.verify(address)
            self._log(f"{STATUS_ICONS.get(result['status'], '')} {address}: {result['status']}")
            results.append(result)
        return results

    def discover_pattern(self, first_name, last_name, domain, patterns=None):
        """Find which address pattern a domain accepts, using one known person.

        Returns {"pattern": ..., "email": ..., "status": ...} or None. Run this once
        per company and apply the winner to everyone else instead of guessing per person.
        """
        patterns = patterns or COMMON_PATTERNS
        domain = (domain or "").strip().lower()
        if not domain or not first_name:
            return None

        mx_hosts = self._mx_for(domain)
        if not mx_hosts:
            self._log(f"No mail server found for {domain}; cannot learn its pattern.")
            return None

        if not smtp_probing_available():
            self._log("This network blocks outbound port 25, so patterns cannot be probed from here.")
            return None

        mx_host = mx_hosts[0]
        if self._is_catch_all(domain, mx_host):
            return {"pattern": patterns[0], "email": None, "status": CATCH_ALL}

        for pattern in patterns:
            candidate = render_pattern(pattern, first_name, last_name, domain)
            if not self.is_well_formed(candidate):
                continue

            status, detail = self._probe(candidate, mx_host)
            self._log(f"{STATUS_ICONS.get(status, '')} tried {candidate} → {status}")
            if status == VALID:
                return {"pattern": pattern, "email": candidate, "status": VALID}

        return None


def sanitize_local_part(value):
    """Make a name safe for the local part of an address.

    Strips accents and drops anything that isn't a letter, digit, dot or hyphen, so
    "Mary van der Berg" and "O'Brien" produce sendable addresses instead of malformed ones.
    """
    import unicodedata

    if not value:
        return ""

    decomposed = unicodedata.normalize("NFKD", str(value))
    ascii_only = "".join(char for char in decomposed if not unicodedata.combining(char))
    ascii_only = ascii_only.encode("ascii", "ignore").decode("ascii").lower()
    ascii_only = ascii_only.replace(" ", "").replace("'", "")
    cleaned = re.sub(r"[^a-z0-9.\-]", "", ascii_only)
    return cleaned.strip(".-")


def render_pattern(pattern, first_name, last_name, domain):
    """Fill an address pattern with sanitized name parts."""
    first = sanitize_local_part(first_name)
    last = sanitize_local_part(last_name)

    replacements = {
        "{firstname}": first,
        "{lastname}": last,
        "{firstname_initial}": first[:1],
        "{lastname_initial}": last[:1],
        "{domain}": (domain or "").strip().lower(),
    }

    rendered = pattern
    for token, value in replacements.items():
        rendered = rendered.replace(token, value)
    return rendered.lower()
