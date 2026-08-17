"""
User profile: who the outreach is coming from.

Everything identity-related (name, contact details, links, positioning) lives here
instead of being hardcoded into prompts and the email signature. Stored as JSON in
the runtime data dir so it survives upgrades and travels with the Docker volume.
"""
import html
import json
import logging
import os

from config.setting import Settings

logger = logging.getLogger(__name__)

PROFILE_PATH = os.path.join(Settings.DATA_DIR, "profile.json")

DEFAULT_PROFILE = {
    "full_name": "",
    "headline": "",
    "phone": "",
    "email": "",
    "links": {
        "LinkedIn": "",
        "GitHub": "",
        "Portfolio": "",
    },
    "highlights": [],
    "target_roles": "",
    "avoid": "",
}


def _merge_defaults(data):
    """Fill missing keys so callers never have to guard on shape."""
    merged = json.loads(json.dumps(DEFAULT_PROFILE))
    for key, value in (data or {}).items():
        if key == "links" and isinstance(value, dict):
            merged["links"].update(value)
        elif key in merged:
            merged[key] = value
    return merged


def load_profile():
    """Read the saved profile, falling back to an empty template."""
    if not os.path.exists(PROFILE_PATH):
        return _merge_defaults({})
    try:
        with open(PROFILE_PATH, "r", encoding="utf-8") as handle:
            return _merge_defaults(json.load(handle))
    except (OSError, json.JSONDecodeError) as exc:
        logger.error(f"Could not read profile at {PROFILE_PATH}: {exc}")
        return _merge_defaults({})


def save_profile(profile):
    """Persist the profile, creating the data dir if needed."""
    os.makedirs(os.path.dirname(PROFILE_PATH), exist_ok=True)
    payload = _merge_defaults(profile)
    with open(PROFILE_PATH, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
    return payload


def is_complete(profile=None):
    """A profile is usable once we at least know who is writing."""
    profile = profile or load_profile()
    return bool(profile.get("full_name", "").strip())


def build_html_signature(profile=None):
    """Render the email signature from the profile. Empty profile → empty signature."""
    profile = profile or load_profile()
    name = (profile.get("full_name") or "").strip()
    if not name:
        return ""

    rows = [f"<strong>{html.escape(name)}</strong>"]

    headline = (profile.get("headline") or "").strip()
    if headline:
        rows.append(html.escape(headline))

    phone = (profile.get("phone") or "").strip()
    if phone:
        rows.append(f"&#128222; {html.escape(phone)}")

    email = (profile.get("email") or "").strip()
    if email:
        safe_email = html.escape(email)
        rows.append(
            f'&#9993; <a href="mailto:{safe_email}" style="color:#1a73e8;text-decoration:none;">{safe_email}</a>'
        )

    link_parts = []
    for label, url in (profile.get("links") or {}).items():
        url = (url or "").strip()
        if not url:
            continue
        link_parts.append(
            f'<a href="{html.escape(url, quote=True)}" style="color:#1a73e8;text-decoration:none;">{html.escape(label)}</a>'
        )
    if link_parts:
        rows.append("&#128279; " + " | ".join(link_parts))

    body = "<br>\n            ".join(rows)
    return f"""
        <br><br>
        <div style="font-family: Arial, sans-serif; font-size: 14px; color: #333;">
            {body}
        </div>
        """


def build_text_signature(profile=None):
    """Plain-text counterpart used for the multipart/alternative text part."""
    profile = profile or load_profile()
    name = (profile.get("full_name") or "").strip()
    if not name:
        return ""

    lines = [name]
    for key in ("headline", "phone", "email"):
        value = (profile.get(key) or "").strip()
        if value:
            lines.append(value)
    for label, url in (profile.get("links") or {}).items():
        url = (url or "").strip()
        if url:
            lines.append(f"{label}: {url}")

    return "\n\n--\n" + "\n".join(lines)


def build_prompt_context(profile=None):
    """A compact block describing the applicant, injected into every AI prompt."""
    profile = profile or load_profile()
    name = (profile.get("full_name") or "").strip()
    if not name:
        return ""

    lines = [f"APPLICANT NAME: {name}"]

    headline = (profile.get("headline") or "").strip()
    if headline:
        lines.append(f"POSITIONING: {headline}")

    target_roles = (profile.get("target_roles") or "").strip()
    if target_roles:
        lines.append(f"TARGET ROLES: {target_roles}")

    highlights = [item.strip() for item in (profile.get("highlights") or []) if str(item).strip()]
    if highlights:
        lines.append("KEY ACHIEVEMENTS TO LEAN ON:")
        lines.extend(f"  - {item}" for item in highlights)

    avoid = (profile.get("avoid") or "").strip()
    if avoid:
        lines.append(f"NEVER SAY / AVOID: {avoid}")

    return "\n".join(lines)


def applicant_name(profile=None):
    """Name to use in prompt phrasing; falls back to a neutral noun."""
    profile = profile or load_profile()
    return (profile.get("full_name") or "").strip() or "the applicant"
