"""
Email address and body generation.

Personalization uses explicit token replacement rather than str.format(). The model
routinely writes literal braces (code snippets, JSON, a stray "{firstname" typo), and
str.format() raised KeyError on those — which left contacts with no emailBody key at
all and blew up later inside the sender's own exception handler.
"""
import logging

from modules.email_verifier import render_pattern, sanitize_local_part

logger = logging.getLogger(__name__)

# Suffixes and honorifics that are not part of a person's usable name.
_HONORIFICS = {"mr", "mrs", "ms", "miss", "dr", "prof", "sir", "er"}
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "md", "mba", "cfa", "pe"}


class EmailGenerator:
    """Generate personalized emails"""

    def __init__(self, progress_callback=None):
        self.contacts = []
        self.progress_callback = progress_callback

    def _log_progress(self, message):
        """Log progress"""
        logger.info(message)
        if self.progress_callback:
            self.progress_callback(message)

    @staticmethod
    def _clean_name_parts(full_name):
        """Split a display name into usable first/last parts."""
        parts = []
        for raw in (full_name or "").split():
            token = raw.strip(" ,.").lower()
            if not token or token in _HONORIFICS or token in _SUFFIXES:
                continue
            parts.append(raw.strip(" ,"))
        return parts

    def parse_names(self, contacts):
        """Parse full names into first and last names."""
        self._log_progress("Parsing names...")

        for contact in contacts:
            name_parts = self._clean_name_parts(contact.get("fullName", ""))

            if not name_parts:
                # Empty or honorific-only name: keep the row so the user can fix it
                # in the grid rather than crashing the whole extraction.
                contact["firstName"] = ""
                contact["lastName"] = ""
                self._log_progress(f"Could not parse a name from {contact.get('fullName', '')!r}")
                continue

            contact["firstName"] = name_parts[0]
            contact["lastName"] = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""
            self._log_progress(f"  {contact['firstName']} {contact['lastName']}".rstrip())

        self.contacts = contacts
        return contacts

    def generate_email_addresses(self, email_template, domain=""):
        """Generate email addresses from a template.

        Supports {firstname}, {lastname}, {firstname_initial}, {lastname_initial} and
        {domain}. Name parts are stripped of accents and punctuation so surnames like
        "van der Berg" or "O'Brien" produce sendable addresses.
        """
        self._log_progress(f"Generating emails with template: {email_template}")

        for contact in self.contacts:
            first = contact.get("firstName", "")
            last = contact.get("lastName", "")

            if not first and not last:
                contact["email"] = ""
                continue

            # Templates from the UI already have the domain baked in; the {domain}
            # token is supported for patterns that come from the learned-pattern cache.
            address = render_pattern(email_template, first, last, domain)
            contact["email"] = address
            self._log_progress(f"  {first} -> {address}")

        return self.contacts

    @staticmethod
    def personalize(template, contact):
        """Replace personalization tokens without choking on literal braces."""
        first = contact.get("firstName", "") or ""
        last = contact.get("lastName", "") or ""
        full = (contact.get("fullName", "") or f"{first} {last}").strip()

        replacements = {
            "{firstname}": first,
            "{first_name}": first,
            "{lastname}": last,
            "{last_name}": last,
            "{fullname}": full,
            "{full_name}": full,
        }

        rendered = template or ""
        for token, value in replacements.items():
            rendered = rendered.replace(token, value)
            rendered = rendered.replace(token.upper(), value)
        return rendered

    def personalize_email_bodies(self, email_body_template):
        """Personalize the email body for each contact."""
        self._log_progress("Personalizing email bodies...")

        for contact in self.contacts:
            # Always set the key, even for unparseable contacts, so downstream sending
            # fails with a clear message instead of a KeyError.
            contact["emailBody"] = self.personalize(email_body_template, contact)

        return self.contacts

    def generate_email_subject(self, subject_template):
        """Generate a personalized subject line per contact."""
        for contact in self.contacts:
            contact["subject"] = self.personalize(subject_template, contact)

        return self.contacts
