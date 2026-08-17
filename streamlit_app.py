import datetime
import hashlib
import logging
import os
import sys
import time
from io import BytesIO

import pandas as pd
import streamlit as st

# Ensure the root directory is accessible for imports
project_root = os.path.dirname(os.path.abspath(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from config.setting import Settings
from config import profile as user_profile
from modules.ai_assistant import AIAssistant, DEFAULT_PERSONA, PERSONAS
from modules.browser_extractor import BrowserNotAvailable, LinkedInExtractor
from modules.email_generator import EmailGenerator
from modules.email_sender import EmailSender
from modules.reply_tracker import ReplyTracker
from modules import email_verifier
from modules.validators import Validators
from utils.db_manager import DBManager
from utils.logger import setup_logger


DEFAULT_PROMPT = (
    "You are an expert career coach writing professional cold outreach. "
    "Keep emails concise and impactful.\n\n"
    "ABOUT THE USER\n"
    "Use the applicant profile supplied below as the source of truth for who is writing."
)

# Hour of the day from which the follow-up queue surfaces itself, once per day.
MORNING_PROMPT_HOUR = 8

EXTRACT_TABS = "My open browser tabs"
EXTRACT_SCREENSHOT = "Screenshot of LinkedIn tabs"
EXTRACT_MANUAL = "Manual entry"

RUN_TYPE_LABELS = {
    "outreach": "Outreach",
    "cover_letter": "Cover Letter",
    "custom_task": "Custom Task",
}

st.set_page_config(page_title="AI Job Assistant", page_icon="🤖", layout="wide")
setup_logger()
logger = logging.getLogger(__name__)

os.makedirs(Settings.DATA_DIR, exist_ok=True)
os.makedirs(Settings.RESUMES_DIR, exist_ok=True)


# ----------------------------------------------------------------------
# Cached helpers
# ----------------------------------------------------------------------

@st.cache_data(show_spinner=False)
def _extract_resume_text(resume_path, mtime, size):
    """Parse a resume PDF once per file version.

    mtime and size are part of the cache key only — they make the cache invalidate
    when the file changes. Without this the AI tab re-parsed the PDF on every single
    rerun (three times per rerun, in fact), which is what made typing feel laggy.
    """
    return AIAssistant().extract_text_from_pdf(resume_path)


def get_resume_text(resume_path):
    if not resume_path or not os.path.exists(resume_path):
        return "No resume provided."
    stat = os.stat(resume_path)
    return _extract_resume_text(resume_path, stat.st_mtime, stat.st_size)


def get_default_system_prompt():
    if os.path.exists(Settings.SYSTEM_PROMPT_PATH):
        with open(Settings.SYSTEM_PROMPT_PATH, "r", encoding="utf-8") as handle:
            return handle.read()
    return DEFAULT_PROMPT


def initialize_session_state():
    if "db" not in st.session_state:
        st.session_state.db = DBManager()
    if "ai" not in st.session_state:
        st.session_state.ai = AIAssistant()

    defaults = {
        "contacts_df": None,
        "ai_drafts": None,
        "ai_generation_error": None,
        "cover_letter_draft": None,
        "custom_task_draft": None,
        "external_prompt": None,
        "cover_letter_error": None,
        "custom_task_error": None,
        "send_index": 0,
        "active_campaign_id": None,
        "target_company": "",
        "ai_company_name": "",
        "ai_jd_text": "",
        "ai_custom_questions": "",
        "ai_custom_task": "",
        "ai_selected_resume_name": "",
        "ai_system_prompt": get_default_system_prompt(),
        "ai_tone": "Professional",
        "ai_personas": [DEFAULT_PERSONA],
        "ai_reuse_saved_results": True,
        "flash_message": "",
        "saved_run_selection": None,
        "saved_run_filter_type": "All",
        "saved_run_filter_company": "",
        "delay": float(Settings.EMAIL_SEND_DELAY),
        "page": "Generate",
        "pending_load": None,
        "confirm_delete": None,
        "confirm_reset": False,
        "followup_wait_days": 2,
        "followup_max": 2,
        "followup_gap_days": 3,
        "followup_max_age_days": 14,
        "followup_drafts": {},
        "followup_nonce": 0,
        "last_reply_scan": "",
        "morning_prompt_dismissed": "",
        # The saved run the on-screen drafts belong to, so edits update it in place.
        "current_generation_id": None,
        # Bumped every time fresh draft content is produced. Streamlit ignores a
        # widget's value= once its key already exists in session state, so reusing a
        # key like "variant_note_0" across two different generations silently kept
        # showing the FIRST generation's text forever, even though the correct new
        # text was already saved to the database. Folding this nonce into every draft
        # widget's key forces a brand-new widget each time, so there is nothing stale
        # to fall back to.
        "draft_nonce": 0,
        "verification_results": {},
        "learned_pattern": None,
        "pasted_screenshot": None,
    }

    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


initialize_session_state()


def list_resume_variants():
    if not os.path.exists(Settings.RESUMES_DIR):
        return []
    return sorted([name for name in os.listdir(Settings.RESUMES_DIR) if name.endswith(".pdf")])


def build_resume_path(resume_name):
    if not resume_name:
        return None
    return os.path.join(Settings.RESUMES_DIR, resume_name)


def compute_text_hash(text):
    normalized = (text or "").strip().encode("utf-8")
    return hashlib.sha256(normalized).hexdigest()


def compute_generation_fingerprint(run_type, company_name, jd_text, resume_name, resume_text_hash,
                                   system_prompt, tone, custom_questions="", personas=None):
    payload = "\n".join([
        run_type,
        (company_name or "").strip(),
        (jd_text or "").strip(),
        (resume_name or "").strip(),
        resume_text_hash,
        (system_prompt or "").strip(),
        (tone or "").strip(),
        (custom_questions or "").strip(),
        ",".join(sorted(personas or [])),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_generation_contexts():
    """Assemble the shared inputs once and derive a fingerprint per run type.

    The old code called a context builder three times per rerun, each re-parsing the
    resume PDF. Everything shared is now computed once.
    """
    company_name = st.session_state.ai_company_name.strip()
    jd_text = st.session_state.ai_jd_text.strip()
    application_questions = st.session_state.ai_custom_questions.strip()
    custom_task = st.session_state.ai_custom_task.strip()
    system_prompt = st.session_state.ai_system_prompt
    tone = st.session_state.ai_tone
    personas = st.session_state.ai_personas or [DEFAULT_PERSONA]
    resume_name = st.session_state.ai_selected_resume_name.strip()
    resume_path = build_resume_path(resume_name) if resume_name else None

    resume_text = get_resume_text(resume_path)
    resume_text_hash = compute_text_hash(resume_text)

    shared = {
        "company_name": company_name,
        "jd_text": jd_text,
        "system_prompt": system_prompt,
        "tone": tone,
        "resume_name": resume_name,
        "resume_path": resume_path,
        "resume_text": resume_text,
        "resume_text_hash": resume_text_hash,
    }

    def _context(run_type, questions, fingerprint_personas):
        context = dict(shared)
        context["custom_questions"] = questions
        context["personas"] = fingerprint_personas
        context["input_fingerprint"] = compute_generation_fingerprint(
            run_type, company_name, jd_text, resume_name, resume_text_hash,
            system_prompt, tone, questions, fingerprint_personas,
        )
        return context

    return {
        "outreach": _context("outreach", application_questions, personas),
        # Cover letters and custom tasks don't vary by persona, so they aren't part
        # of the key. They DO vary by their own instruction text, which the previous
        # version left out of the cover-letter fingerprint entirely — two runs that
        # differed only in the questions box collided on one cache entry.
        "cover_letter": _context("cover_letter", "", []),
        "custom_task": _context("custom_task", custom_task, []),
    }


# ----------------------------------------------------------------------
# Persistence
# ----------------------------------------------------------------------

def save_outreach_generation(context, drafts):
    prompt_text = st.session_state.ai.build_outreach_prompt(
        context["jd_text"], context["company_name"], context["resume_text"],
        context["system_prompt"], context["tone"], context["custom_questions"], context["personas"],
    )
    generation_id = st.session_state.db.save_ai_generation(
        run_type="outreach",
        company_name=context["company_name"],
        jd_text=context["jd_text"],
        input_fingerprint=context["input_fingerprint"],
        resume_name=context["resume_name"],
        resume_text_hash=context["resume_text_hash"],
        system_prompt=context["system_prompt"],
        tone=context["tone"],
        custom_questions=context["custom_questions"],
        linkedin_note=drafts.get("linkedin_note", ""),
        email_subject=drafts.get("email_subject", ""),
        email_body=drafts.get("email_body", ""),
        application_answers=drafts.get("application_answers", []),
        prompt_text=prompt_text,
    )
    if generation_id and drafts.get("variants"):
        st.session_state.db.save_generation_variants(generation_id, drafts["variants"])
    return generation_id


def save_cover_letter_generation(context, cover_letter):
    prompt_text = st.session_state.ai.build_cover_letter_prompt(
        context["jd_text"], context["company_name"], context["resume_text"],
        context["system_prompt"], context["tone"],
    )
    return st.session_state.db.save_ai_generation(
        run_type="cover_letter",
        company_name=context["company_name"],
        jd_text=context["jd_text"],
        input_fingerprint=context["input_fingerprint"],
        resume_name=context["resume_name"],
        resume_text_hash=context["resume_text_hash"],
        system_prompt=context["system_prompt"],
        tone=context["tone"],
        custom_questions="",
        cover_letter=cover_letter,
        prompt_text=prompt_text,
    )


def save_custom_task_generation(context, custom_task_response):
    prompt_text = st.session_state.ai.build_custom_task_prompt(
        context["jd_text"], context["company_name"], context["resume_text"],
        context["system_prompt"], context["custom_questions"], context["tone"],
    )
    # A custom task stores its instruction in custom_questions and its output in
    # cover_letter. load_saved_generation knows to route those back correctly.
    return st.session_state.db.save_ai_generation(
        run_type="custom_task",
        company_name=context["company_name"],
        jd_text=context["jd_text"],
        input_fingerprint=context["input_fingerprint"],
        resume_name=context["resume_name"],
        resume_text_hash=context["resume_text_hash"],
        system_prompt=context["system_prompt"],
        tone=context["tone"],
        custom_questions=context["custom_questions"],
        cover_letter=custom_task_response,
        prompt_text=prompt_text,
    )


def request_load(record, flash_msg=None):
    """Queue a saved run to be restored at the start of the next rerun.

    Writing widget-backed session keys directly raises StreamlitAPIException once the
    widgets exist, which is what happened whenever a cache hit fired mid-script. The
    load is deferred to before any widget is created.
    """
    st.session_state.pending_load = {"record": record, "flash": flash_msg}


def apply_pending_load():
    """Restore a queued saved run. Runs before any widget is instantiated."""
    pending = st.session_state.pending_load
    if not pending:
        return

    st.session_state.pending_load = None
    record = pending["record"]

    # Loading a run is always in service of editing it, so follow it to the editor.
    st.session_state.page = "Generate"
    st.session_state.current_generation_id = record["id"]

    st.session_state.ai_company_name = record["company_name"] or ""
    st.session_state.ai_jd_text = record["jd_text"] or ""
    st.session_state.ai_system_prompt = record["system_prompt"] or get_default_system_prompt()
    st.session_state.ai_tone = record["tone"] or "Professional"
    if record["resume_name"] in list_resume_variants():
        st.session_state.ai_selected_resume_name = record["resume_name"]
    st.session_state.target_company = record["company_name"] or ""
    st.session_state.ai_generation_error = None
    st.session_state.cover_letter_error = None
    st.session_state.custom_task_error = None
    st.session_state.external_prompt = None

    run_type = record["run_type"]
    if run_type == "outreach":
        # Only an outreach run's custom_questions column holds application questions.
        st.session_state.ai_custom_questions = record["custom_questions"] or ""
        variants = st.session_state.db.get_generation_variants(record["id"])
        if not variants:
            # Runs saved before personas existed have a single flattened draft.
            variants = [{
                "persona": DEFAULT_PERSONA,
                "linkedin_note": record["linkedin_note"],
                "email_subject": record["email_subject"],
                "email_body": record["email_body"],
            }]
        st.session_state.ai_personas = [
            variant["persona"] for variant in variants if variant["persona"] in PERSONAS
        ] or [DEFAULT_PERSONA]
        st.session_state.ai_drafts = {
            "variants": variants,
            "application_answers": record["application_answers"],
            "linkedin_note": variants[0]["linkedin_note"],
            "email_subject": variants[0]["email_subject"],
            "email_body": variants[0]["email_body"],
        }
    elif run_type == "cover_letter":
        st.session_state.cover_letter_draft = record["cover_letter"]
    elif run_type == "custom_task":
        # For custom tasks this column is the instruction, not application questions.
        st.session_state.ai_custom_task = record["custom_questions"] or ""
        st.session_state.custom_task_draft = record["cover_letter"]

    # Loading a run puts fresh text on screen, so it needs a fresh widget nonce too —
    # otherwise a load right after a generation shows the generation's leftover text.
    st.session_state.draft_nonce += 1

    if pending["flash"]:
        st.session_state.flash_message = pending["flash"]


def persist_draft_edits():
    """Write any on-screen edits back to the saved run they belong to.

    Generations are saved the moment they are produced, but edits made afterwards in
    the text boxes live only in session state. This flushes them so starting a new
    application never silently discards rewritten copy.
    """
    generation_id = st.session_state.current_generation_id
    if not generation_id:
        return False

    db = st.session_state.db
    saved = False

    drafts = st.session_state.ai_drafts
    if drafts and drafts.get("variants"):
        # Read the widgets rather than the stored variants. This runs from an on_click
        # callback, which fires before the page renders — so the variant dicts still
        # hold the pre-edit text, while the widget state already has what was typed.
        # Must use the same nonce-scoped key the widgets were actually created with,
        # or this silently misses real edits and falls back to the pre-edit text.
        nonce = st.session_state.draft_nonce
        variants = []
        for index, variant in enumerate(drafts["variants"]):
            variants.append({
                "persona": variant["persona"],
                "linkedin_note": st.session_state.get(f"variant_note_{nonce}_{index}", variant.get("linkedin_note", "")),
                "email_subject": st.session_state.get(f"variant_subject_{nonce}_{index}", variant.get("email_subject", "")),
                "email_body": st.session_state.get(f"variant_body_{nonce}_{index}", variant.get("email_body", "")),
            })

        db.save_generation_variants(generation_id, variants)
        primary = variants[0]
        db.update_ai_generation_outputs(
            generation_id,
            linkedin_note=primary["linkedin_note"],
            email_subject=primary["email_subject"],
            email_body=primary["email_body"],
        )
        saved = True

    # Cover letters and custom tasks both live in the cover_letter column.
    letter = (
        st.session_state.get(f"edit_cover_letter_{st.session_state.draft_nonce}")
        or st.session_state.get(f"edit_custom_task_{st.session_state.draft_nonce}")
        or st.session_state.cover_letter_draft
        or st.session_state.custom_task_draft
    )
    if letter:
        db.update_ai_generation_outputs(generation_id, cover_letter=letter)
        saved = True

    return saved


# State that belongs to one application. Everything else — credentials, profile,
# resumes, tone, personas, system prompt — is a preference and survives a reset.
RESET_KEYS = {
    "ai_company_name": "",
    "ai_jd_text": "",
    "ai_custom_questions": "",
    "ai_custom_task": "",
    "ai_drafts": None,
    "cover_letter_draft": None,
    "custom_task_draft": None,
    "ai_generation_error": None,
    "cover_letter_error": None,
    "custom_task_error": None,
    "external_prompt": None,
    "current_generation_id": None,
    "contacts_df": None,
    "target_company": "",
    "send_index": 0,
    "active_campaign_id": None,
    "verification_results": {},
    "learned_pattern": None,
    "pasted_screenshot": None,
}


def start_new_application(save_first=True):
    """Clear the current application and begin a fresh one."""
    saved = persist_draft_edits() if save_first else False

    for key, value in RESET_KEYS.items():
        st.session_state[key] = value

    # Not strictly required now that every widget key is scoped by draft_nonce (a new
    # generation always gets a fresh key regardless), but still worth doing so old
    # per-generation widget state doesn't accumulate in session_state indefinitely
    # over a long session.
    for key in list(st.session_state.keys()):
        if key.startswith(("variant_note_", "variant_subject_", "variant_body_",
                           "edit_cover_letter_", "edit_custom_task_")):
            del st.session_state[key]

    st.session_state.confirm_reset = False
    st.session_state.page = "Generate"
    st.session_state.flash_message = (
        "Started a new application. Your previous work is saved in the Library."
        if saved
        else "Started a new application."
    )


def has_work_in_progress():
    """Whether anything application-specific is currently loaded."""
    return any([
        st.session_state.ai_company_name.strip(),
        st.session_state.ai_jd_text.strip(),
        st.session_state.ai_drafts,
        st.session_state.cover_letter_draft,
        st.session_state.custom_task_draft,
        st.session_state.contacts_df is not None,
    ])


def clear_drafts(keep=None):
    """Reset generated output, optionally keeping one kind."""
    for key in ("ai_drafts", "cover_letter_draft", "custom_task_draft"):
        if key != keep:
            st.session_state[key] = None
    for key in ("ai_generation_error", "cover_letter_error", "custom_task_error"):
        st.session_state[key] = None


def render_manual_fallback(error_state, state_key_prefix):
    if not error_state:
        return

    st.error(error_state["error"])
    fallback = error_state.get("manual_fallback", {})
    prompt = fallback.get("prompt", "").strip()
    if not prompt:
        return

    st.warning("The model request failed. Copy the exact prompt below to use it in another chatbot.")
    st.text_area(
        fallback.get("label", "Prompt used"),
        value=prompt,
        height=360,
        key=f"{state_key_prefix}_manual_fallback_prompt",
    )


# ----------------------------------------------------------------------
# Sidebar / navigation
# ----------------------------------------------------------------------

PAGES = ["Generate", "Outreach", "Follow-ups", "Library", "Pipeline", "History", "Settings"]


def _open_reset_confirm():
    st.session_state.confirm_reset = True


def _cancel_reset_confirm():
    st.session_state.confirm_reset = False


def _confirm_reset():
    start_new_application(save_first=st.session_state.get("reset_save_edits", True))


def render_new_application_control():
    """Sidebar control for clearing the current application and starting a fresh one.

    Every button here uses on_click rather than an inline `if st.button(): st.rerun()`.
    The sidebar renders before the page body, so calling st.rerun() here would abort the
    script before the page's widgets were instantiated — and Streamlit discards the state
    of any widget that did not render, silently wiping the company and JD boxes.
    Callbacks run before the script instead, so one clean pass renders everything.
    """
    working = has_work_in_progress()

    if not st.session_state.confirm_reset:
        st.sidebar.button(
            "✨ New application",
            use_container_width=True,
            disabled=not working,
            on_click=_open_reset_confirm,
            help="Clear this company, JD, drafts and contacts to start fresh. Your work stays in the Library."
            if working else "Nothing to clear yet.",
        )
        if working and st.session_state.ai_company_name.strip():
            st.sidebar.caption(f"Current: **{st.session_state.ai_company_name.strip()}**")
        return

    # Confirmation state — spell out exactly what happens before wiping anything.
    if st.session_state.send_index and st.session_state.active_campaign_id:
        st.sidebar.warning("A campaign is part-way through sending. Resetting abandons the rest of it.")
    else:
        st.sidebar.info("Clears the company, JD, drafts and contacts. Saved runs are kept.")

    st.sidebar.checkbox(
        "Save my edits first",
        value=True,
        key="reset_save_edits",
        help="Writes any changes you made to the drafts back to the saved run before clearing.",
        disabled=st.session_state.current_generation_id is None,
    )

    confirm_col, cancel_col = st.sidebar.columns(2)
    confirm_col.button("Start fresh", type="primary", use_container_width=True, on_click=_confirm_reset)
    cancel_col.button("Cancel", use_container_width=True, on_click=_cancel_reset_confirm)


def render_sidebar():
    st.sidebar.title("🤖 Job Assistant")

    st.sidebar.radio("Go to", PAGES, key="page", label_visibility="collapsed")

    st.sidebar.markdown("---")
    render_new_application_control()
    st.sidebar.markdown("---")

    profile = user_profile.load_profile()
    if not user_profile.is_complete(profile):
        st.sidebar.warning("Set up your profile in Settings — your name and signature come from it.")
    if not Settings.GEMINI_API_KEY:
        st.sidebar.warning("No Gemini API key set. Add it in Settings.")
    if not (Settings.SENDER_EMAIL and Settings.SENDER_PASSWORD):
        st.sidebar.warning("No Gmail credentials set. Add them in Settings.")

    company = st.session_state.ai_company_name or st.session_state.target_company
    if company:
        st.sidebar.caption(f"Working on: **{company}**")

    try:
        due = followups_due_count()
    except Exception:
        due = 0
    if due:
        st.sidebar.caption(f"↩ **{due}** follow-up(s) due")

    sent_today = st.session_state.db.count_sends_since(
        datetime.date.today().strftime("%Y-%m-%d 00:00:00")
    )
    if sent_today:
        remaining = max(Settings.DAILY_SEND_LIMIT - sent_today, 0)
        st.sidebar.caption(f"Sent today: {sent_today} · {remaining} left before the daily guard")


# ----------------------------------------------------------------------
# Generate page
# ----------------------------------------------------------------------

def render_exact_match_panel(contexts):
    outreach_context = contexts["outreach"]
    if not outreach_context["company_name"] or not outreach_context["jd_text"]:
        return

    db = st.session_state.db
    matches = {
        "outreach": db.find_ai_generation_by_fingerprint("outreach", contexts["outreach"]["input_fingerprint"]),
        "cover_letter": db.find_ai_generation_by_fingerprint("cover_letter", contexts["cover_letter"]["input_fingerprint"]),
        "custom_task": db.find_ai_generation_by_fingerprint("custom_task", contexts["custom_task"]["input_fingerprint"]),
    }

    if not any(matches.values()):
        return

    st.info("Saved results already exist for these exact inputs — restore them without calling Gemini again.")
    columns = st.columns(3)
    for column, (run_type, match) in zip(columns, matches.items()):
        if not match:
            continue
        column.button(
            f"Load saved {RUN_TYPE_LABELS[run_type].lower()}",
            key=f"load_exact_{run_type}",
            on_click=request_load,
            args=(match, f"Loaded saved {RUN_TYPE_LABELS[run_type].lower()} from {match['timestamp']}."),
            use_container_width=True,
        )


def _run_outreach_generation(context):
    ai = st.session_state.ai
    with st.spinner(f"Writing outreach for {len(context['personas'])} recipient type(s)..."):
        drafts = ai.generate_outreach_drafts(
            context["jd_text"], context["company_name"], context["resume_text"],
            context["system_prompt"], context["tone"], context["custom_questions"], context["personas"],
        )

    if "error" in drafts:
        clear_drafts()
        st.session_state.ai_generation_error = drafts
        return

    clear_drafts()
    st.session_state.ai_drafts = drafts
    st.session_state.target_company = context["company_name"]
    st.session_state.current_generation_id = save_outreach_generation(context, drafts)
    st.session_state.draft_nonce += 1
    st.success(f"Generated {len(drafts['variants'])} persona variant(s) and saved locally.")


def _run_cover_letter_generation(context):
    ai = st.session_state.ai
    with st.spinner("Writing cover letter..."):
        result = ai.generate_cover_letter(
            context["jd_text"], context["company_name"], context["resume_text"],
            context["system_prompt"], context["tone"],
        )

    if "error" in result:
        clear_drafts()
        st.session_state.cover_letter_error = result
        return

    clear_drafts()
    st.session_state.cover_letter_draft = result.get("cover_letter", "")
    st.session_state.current_generation_id = save_cover_letter_generation(
        context, st.session_state.cover_letter_draft
    )
    st.session_state.draft_nonce += 1
    st.success("Cover letter generated and saved locally.")


def _run_custom_task_generation(context):
    ai = st.session_state.ai
    with st.spinner("Generating custom task response..."):
        result = ai.generate_custom_task(
            context["jd_text"], context["company_name"], context["resume_text"],
            context["system_prompt"], context["custom_questions"], context["tone"],
        )

    if "error" in result:
        clear_drafts()
        st.session_state.custom_task_error = result
        return

    clear_drafts()
    st.session_state.custom_task_draft = result.get("custom_task", "")
    st.session_state.current_generation_id = save_custom_task_generation(
        context, st.session_state.custom_task_draft
    )
    st.session_state.draft_nonce += 1
    st.success("Custom task response generated and saved locally.")


def render_generate_page():
    st.header("Generate")
    st.caption("Write outreach tailored to each kind of recipient, plus cover letters and one-off tasks.")

    if st.session_state.flash_message:
        st.success(st.session_state.flash_message)
        st.session_state.flash_message = ""

    col_left, col_right = st.columns([2, 1])

    with col_left:
        st.text_input("Target Company", key="ai_company_name", placeholder="Acme Corp")
        st.text_area("Job Description", key="ai_jd_text", height=280, placeholder="Paste the full JD here.")
        with st.expander("Extra application questions (optional)"):
            st.text_area(
                "Questions from the application form",
                key="ai_custom_questions",
                height=140,
                label_visibility="collapsed",
            )
        with st.expander("Custom task (optional)"):
            st.text_area(
                "A one-off instruction, e.g. 'Write a YC-style reachout letter to the founder'",
                key="ai_custom_task",
                height=140,
                label_visibility="collapsed",
            )

    with col_right:
        st.multiselect(
            "Write for these recipients",
            options=list(PERSONAS.keys()),
            key="ai_personas",
            help="Each one gets its own note, subject and body — a recruiter and a tech lead read for different things.",
        )
        st.select_slider(
            "Tone",
            options=["Strictly Formal", "Professional", "Conversational", "Aggressive / Startup"],
            key="ai_tone",
        )

        available_resumes = list_resume_variants()
        if available_resumes:
            if st.session_state.ai_selected_resume_name not in available_resumes:
                st.session_state.ai_selected_resume_name = available_resumes[0]
            st.selectbox(
                "Resume",
                options=available_resumes,
                format_func=lambda value: value.replace(".pdf", ""),
                key="ai_selected_resume_name",
            )
        else:
            st.warning("Upload a resume in Settings to give the AI something to work from.")

        st.checkbox("Reuse saved results for identical inputs", key="ai_reuse_saved_results")

        with st.expander("System prompt"):
            st.text_area("Instructions", key="ai_system_prompt", height=260, label_visibility="collapsed")
            if st.button("Save as default", use_container_width=True):
                with open(Settings.SYSTEM_PROMPT_PATH, "w", encoding="utf-8") as handle:
                    handle.write(st.session_state.ai_system_prompt)
                st.success("Saved.")

    contexts = build_generation_contexts()
    render_exact_match_panel(contexts)

    st.markdown("---")

    task_type = st.radio(
        "What do you want to generate?",
        ["Outreach Elements", "Cover Letter", "Custom Task"],
        horizontal=True,
    )
    run_type = {"Outreach Elements": "outreach", "Cover Letter": "cover_letter", "Custom Task": "custom_task"}[task_type]
    context = contexts[run_type]

    action_col1, action_col2 = st.columns(2)

    with action_col1:
        if st.button(f"Generate {task_type}", type="primary", use_container_width=True):
            st.session_state.external_prompt = None
            problem = _validate_generation_inputs(run_type, context)
            if problem:
                st.warning(problem)
            elif not st.session_state.ai.is_configured():
                st.error("Add your Gemini API key in Settings first.")
            else:
                cached = None
                if st.session_state.ai_reuse_saved_results:
                    cached = st.session_state.db.find_ai_generation_by_fingerprint(
                        run_type, context["input_fingerprint"]
                    )
                if cached:
                    request_load(
                        cached,
                        f"Loaded saved {RUN_TYPE_LABELS[run_type].lower()} from {cached['timestamp']} "
                        "instead of calling Gemini again.",
                    )
                    st.rerun()
                elif run_type == "outreach":
                    _run_outreach_generation(context)
                elif run_type == "cover_letter":
                    _run_cover_letter_generation(context)
                else:
                    _run_custom_task_generation(context)

    with action_col2:
        if st.button("Copy prompt for another chatbot", use_container_width=True):
            problem = _validate_generation_inputs(run_type, context)
            if problem:
                st.warning(problem)
            else:
                ai = st.session_state.ai
                if run_type == "outreach":
                    prompt_text = ai.build_external_outreach_prompt(
                        context["jd_text"], context["company_name"], context["resume_text"],
                        context["system_prompt"], context["tone"], context["custom_questions"],
                        context["personas"],
                    )
                elif run_type == "cover_letter":
                    prompt_text = ai.build_external_cover_letter_prompt(
                        context["jd_text"], context["company_name"], context["resume_text"],
                        context["system_prompt"], context["tone"],
                    )
                else:
                    prompt_text = ai.build_external_custom_task_prompt(
                        context["jd_text"], context["company_name"], context["resume_text"],
                        context["system_prompt"], context["custom_questions"], context["tone"],
                    )
                clear_drafts()
                st.session_state.external_prompt = prompt_text

    render_manual_fallback(st.session_state.ai_generation_error, "outreach")
    render_outreach_output()

    if st.session_state.cover_letter_draft is not None:
        st.markdown("---")
        st.subheader("Cover Letter")
        # Keyed by draft_nonce so a new generation gets a fresh widget instead of
        # silently redisplaying whatever a previous generation's box last held.
        st.session_state.cover_letter_draft = st.text_area(
            "Cover letter", value=st.session_state.cover_letter_draft, height=400,
            key=f"edit_cover_letter_{st.session_state.draft_nonce}",
        )
    render_manual_fallback(st.session_state.cover_letter_error, "cover_letter")

    if st.session_state.custom_task_draft is not None:
        st.markdown("---")
        st.subheader("Custom Task Output")
        st.session_state.custom_task_draft = st.text_area(
            "Output", value=st.session_state.custom_task_draft, height=400,
            key=f"edit_custom_task_{st.session_state.draft_nonce}",
        )
    render_manual_fallback(st.session_state.custom_task_error, "custom_task")

    if st.session_state.external_prompt:
        st.markdown("---")
        st.subheader("Prompt for an external chatbot")
        st.code(st.session_state.external_prompt, language="markdown")


def _validate_generation_inputs(run_type, context):
    if not context["company_name"]:
        return "Add a target company."
    if not context["jd_text"]:
        return "Paste the job description."
    if run_type == "custom_task" and not context["custom_questions"]:
        return "Describe the custom task you want."
    if run_type == "outreach" and not st.session_state.ai_personas:
        return "Pick at least one recipient type."
    return None


def render_outreach_output():
    """Render one editable block per persona. Edits are written back to session state."""
    drafts = st.session_state.ai_drafts
    if not drafts:
        return

    variants = drafts.get("variants") or []
    if not variants:
        return

    st.markdown("---")
    st.subheader("Outreach Drafts")
    st.caption("Edits here are used when you send — they carry into the Outreach page.")

    # draft_nonce makes these keys unique per generation. Without it, "variant_note_0"
    # from an EARLIER generation for a different company stays in session_state
    # forever, and Streamlit silently ignores the fresh value= on every later
    # generation that reuses index 0 — the box (and the corrupted copy stored back
    # into `variant` below) keeps showing the first generation's text no matter what
    # you generate next. Confirmed in production: a generation for "NYCM Insurance"
    # displayed and would have sent copy actually written for "W. L. Gore &
    # Associates" from the prior generation, even though the correct NYCM copy was
    # already saved to the database at generation time.
    nonce = st.session_state.draft_nonce
    tabs = st.tabs([variant["persona"] for variant in variants])
    for index, (tab, variant) in enumerate(zip(tabs, variants)):
        with tab:
            note = st.text_area(
                f"LinkedIn connection note ({len(variant['linkedin_note'])}/300 chars)",
                value=variant["linkedin_note"],
                height=110,
                key=f"variant_note_{nonce}_{index}",
            )
            subject = st.text_input(
                "Cold email subject", value=variant["email_subject"], key=f"variant_subject_{nonce}_{index}"
            )
            body = st.text_area(
                "Cold email body", value=variant["email_body"], height=300, key=f"variant_body_{nonce}_{index}"
            )

            # Capture the edits. The previous version rendered these widgets and threw
            # the return values away, so anything typed here never reached the sender.
            variant["linkedin_note"] = note
            variant["email_subject"] = subject
            variant["email_body"] = body

            if len(note) > 300:
                st.warning(f"This note is {len(note)} characters — LinkedIn will reject anything over 300.")

    # Keep the flattened copy in step with the first variant.
    drafts["linkedin_note"] = variants[0]["linkedin_note"]
    drafts["email_subject"] = variants[0]["email_subject"]
    drafts["email_body"] = variants[0]["email_body"]

    answers = drafts.get("application_answers", [])
    if answers:
        with st.expander(f"Application answers ({len(answers)})", expanded=False):
            for item in answers:
                st.markdown(f"**{item.get('question', '')}**")
                st.write(item.get("answer", ""))


# ----------------------------------------------------------------------
# Outreach page
# ----------------------------------------------------------------------

def variants_by_persona():
    drafts = st.session_state.ai_drafts or {}
    return {variant["persona"]: variant for variant in drafts.get("variants", [])}


def resolve_message(contact, subject_template, body_template):
    """Pick the right copy for a contact based on its persona, then personalize it."""
    variants = variants_by_persona()
    persona = contact.get("persona") or DEFAULT_PERSONA
    variant = variants.get(persona)

    subject = variant["email_subject"] if variant else subject_template
    body = variant["email_body"] if variant else body_template

    return (
        EmailGenerator.personalize(subject, contact),
        EmailGenerator.personalize(body, contact),
    )


def run_extraction(extraction_mode, manual_names, screenshot_bytes):
    """Fetch contacts and seed the review grid."""
    try:
        extractor = LinkedInExtractor()
        if extraction_mode == EXTRACT_TABS:
            contacts = extractor.read_open_browser_tabs()
        elif extraction_mode == EXTRACT_SCREENSHOT:
            if not screenshot_bytes:
                st.warning("Paste or upload a screenshot first.")
                return False
            contacts = extractor.extract_from_tabs_screenshot(BytesIO(screenshot_bytes))
        else:
            contacts = extractor.extract_from_clipboard(manual_names)
    except BrowserNotAvailable as exc:
        st.error(str(exc))
        return False
    except Exception as exc:
        logger.exception("Extraction failed")
        st.error(f"Extraction failed: {exc}")
        return False

    if not contacts:
        st.warning("No contacts were found.")
        return False

    generator = EmailGenerator()
    contacts = generator.parse_names(contacts)

    frame = pd.DataFrame(contacts)
    frame["persona"] = frame.get("headline", pd.Series([""] * len(frame))).apply(guess_persona)
    frame["email"] = ""
    frame["verified"] = ""

    columns = [col for col in ["fullName", "firstName", "lastName", "headline", "persona", "email", "verified"]
               if col in frame.columns]
    st.session_state.contacts_df = frame[columns]
    st.session_state.send_index = 0
    st.session_state.active_campaign_id = None
    st.session_state.verification_results = {}
    return True


def guess_persona(headline):
    """Pre-tag a contact from their LinkedIn headline. Always overridable in the grid."""
    text = (headline or "").lower()
    if not text:
        return DEFAULT_PERSONA
    if any(word in text for word in ("recruit", "talent", "hr ", "human resources", "people ops", "sourcer", "staffing")):
        return "Recruiter / HR"
    if any(word in text for word in ("founder", "ceo", "cto", "chief", "vp ", "president", "partner")):
        return "Founder / Executive"
    if any(word in text for word in ("manager", "head of", "director", "lead ", "tech lead")):
        return "Technical Hiring Manager"
    if any(word in text for word in ("engineer", "developer", "scientist", "researcher", "architect", "analyst")):
        return "Engineer / Future Peer"
    return DEFAULT_PERSONA


def render_extraction_step():
    st.subheader("1 · Find your contacts")

    mode = st.radio(
        "How do you want to pull in names?",
        [EXTRACT_TABS, EXTRACT_SCREENSHOT, EXTRACT_MANUAL],
        horizontal=True,
    )

    manual_names = ""
    screenshot_bytes = None

    if mode == EXTRACT_TABS:
        if LinkedInExtractor.is_browser_available():
            st.success(
                "Just open the LinkedIn profiles you want in your normal browser, then scan. "
                "No setup, no separate window."
            )
        else:
            st.warning(
                "Reading open tabs needs Windows and the `uiautomation` package.\n\n"
                "Install it with `pip install uiautomation`, or use the screenshot option."
            )
        st.caption(
            "Reads the titles of the tabs you already have open in Brave, Chrome or Edge — "
            "the same text the taskbar shows. Page content is never read, and nothing is "
            "clicked, navigated or scraped."
        )

    elif mode == EXTRACT_SCREENSHOT:
        st.caption("Take a screenshot (Win+Shift+S), then paste it straight in — no need to save a file.")
        try:
            from streamlit_paste_button import paste_image_button

            pasted = paste_image_button("📋 Paste screenshot from clipboard", key="paste_tabs")
            if pasted.image_data is not None:
                buffer = BytesIO()
                pasted.image_data.save(buffer, format="PNG")
                st.session_state.pasted_screenshot = buffer.getvalue()
        except ImportError:
            st.info("Install streamlit-paste-button to paste directly from the clipboard.")

        uploaded = st.file_uploader("...or upload a file", type=["png", "jpg", "jpeg", "webp"])
        if uploaded is not None:
            st.session_state.pasted_screenshot = uploaded.getvalue()

        screenshot_bytes = st.session_state.pasted_screenshot
        if screenshot_bytes:
            st.image(screenshot_bytes, caption="Screenshot to read", width=420)
            if st.button("Clear screenshot"):
                st.session_state.pasted_screenshot = None
                st.rerun()

    else:
        manual_names = st.text_area("One name per line", height=150)

    if st.button("Scan for contacts", type="primary"):
        if run_extraction(mode, manual_names, screenshot_bytes):
            st.rerun()


@st.cache_data(ttl=600, show_spinner=False)
def _smtp_probing_available():
    """Cached so the port-25 reachability check runs once, not on every rerun."""
    return email_verifier.smtp_probing_available()


def render_addresses_step(domain):
    """Build and verify addresses for the current contact list."""
    st.subheader("2 · Work out their email addresses")

    remembered = st.session_state.db.get_email_pattern(domain) if domain else None
    if remembered:
        st.caption(f"Remembered pattern for {domain}: `{remembered['pattern']}` ({remembered['confidence']})")

    preset_options = email_verifier.COMMON_PATTERNS + ["Custom..."]
    default_index = preset_options.index(remembered["pattern"]) if remembered and remembered["pattern"] in preset_options else 0

    pattern_choice = st.selectbox("Address pattern", preset_options, index=default_index)
    if pattern_choice == "Custom...":
        pattern = st.text_input("Custom pattern", value="{firstname}.{lastname}@{domain}")
    else:
        pattern = pattern_choice

    probing = _smtp_probing_available()
    if not probing:
        st.caption(
            "⚠️ This network blocks outbound port 25, so mailbox-level checks aren't possible here. "
            "Addresses are still checked for valid syntax and a working mail server on the domain."
        )

    col1, col2, col3 = st.columns(3)

    with col1:
        if st.button("Apply pattern", use_container_width=True):
            frame = st.session_state.contacts_df.copy()
            frame["email"] = frame.apply(
                lambda row: email_verifier.render_pattern(
                    pattern, row.get("firstName", ""), row.get("lastName", ""), domain
                ),
                axis=1,
            )
            frame["verified"] = ""
            st.session_state.contacts_df = frame
            st.rerun()

    with col2:
        learn_disabled = (
            not domain or not probing
            or st.session_state.contacts_df is None or st.session_state.contacts_df.empty
        )
        if st.button("Learn this company's pattern", use_container_width=True, disabled=learn_disabled,
                     help="Tries each common pattern against the first contact and applies whichever the mail server accepts."):
            first = st.session_state.contacts_df.iloc[0]
            with st.spinner(f"Probing {domain} to find the right pattern..."):
                verifier = email_verifier.EmailVerifier()
                found = verifier.discover_pattern(first.get("firstName", ""), first.get("lastName", ""), domain)

            if found and found["status"] == email_verifier.VALID:
                st.session_state.db.remember_email_pattern(domain, found["pattern"])
                frame = st.session_state.contacts_df.copy()
                frame["email"] = frame.apply(
                    lambda row: email_verifier.render_pattern(
                        found["pattern"], row.get("firstName", ""), row.get("lastName", ""), domain
                    ),
                    axis=1,
                )
                frame["verified"] = ""
                st.session_state.contacts_df = frame
                st.success(f"{domain} uses `{found['pattern']}` — applied to everyone and remembered.")
                st.rerun()
            elif found and found["status"] == email_verifier.CATCH_ALL:
                st.warning(f"{domain} accepts mail for any address, so its pattern can't be confirmed this way.")
            else:
                st.error(f"No pattern was accepted by {domain}. The addresses may need to be found another way.")

    with col3:
        verify_disabled = st.session_state.contacts_df is None or st.session_state.contacts_df.empty
        if st.button("Verify addresses", use_container_width=True, disabled=verify_disabled,
                     help="Asks each mail server whether it would accept the address, without sending anything."):
            frame = st.session_state.contacts_df.copy()
            addresses = [addr for addr in frame["email"].tolist() if addr]
            if not addresses:
                st.warning("Apply a pattern first so there are addresses to check.")
            else:
                with st.spinner(f"Checking {len(addresses)} addresses..."):
                    verifier = email_verifier.EmailVerifier()
                    results = {item["email"]: item for item in verifier.verify_many(addresses)}
                st.session_state.verification_results = results
                frame["verified"] = frame["email"].map(
                    lambda addr: email_verifier.STATUS_ICONS.get(
                        results.get(addr, {}).get("status", email_verifier.UNKNOWN), ""
                    ) + " " + results.get(addr, {}).get("status", "")
                    if addr else ""
                )
                st.session_state.contacts_df = frame
                st.rerun()

    results = st.session_state.verification_results
    if results:
        counts = {}
        for item in results.values():
            counts[item["status"]] = counts.get(item["status"], 0) + 1
        summary = " · ".join(
            f"{email_verifier.STATUS_ICONS.get(status, '')} {count} {status}" for status, count in counts.items()
        )
        st.caption(f"Verification: {summary}")


def render_outreach_page():
    st.header("Outreach")

    render_extraction_step()

    if st.session_state.contacts_df is None or st.session_state.contacts_df.empty:
        st.info("Scan for contacts to continue.")
        return

    st.markdown("---")

    col_left, col_right = st.columns(2)
    with col_left:
        target_company = st.text_input(
            "Target company",
            value=st.session_state.target_company or st.session_state.ai_company_name,
            help="Used to group campaigns in History.",
        )
        # Committed on every rerun, not only when a button is pressed, so the campaign
        # can never be logged under a stale company name.
        st.session_state.target_company = target_company
    with col_right:
        domain = st.text_input("Company email domain", placeholder="acme.com").strip().lower()

    render_addresses_step(domain)

    st.markdown("---")
    st.subheader("3 · Review contacts")

    drafts = st.session_state.ai_drafts
    if drafts and drafts.get("variants"):
        personas_available = [variant["persona"] for variant in drafts["variants"]]
        st.caption(f"Using your generated drafts. Persona copy available for: {', '.join(personas_available)}.")
    else:
        st.caption("No generated drafts loaded — the fallback subject and body below will be used for everyone.")

    # Deliberately unkeyed: with a key, Streamlit stores the edit deltas separately and
    # re-applies them on top of the dataframe we just wrote back, so deletions and edits
    # get applied twice.
    edited = st.data_editor(
        st.session_state.contacts_df,
        num_rows="dynamic",
        width="stretch",
        column_config={
            "persona": st.column_config.SelectboxColumn(
                "Recipient type", options=list(PERSONAS.keys()), required=False,
                help="Which version of the copy this person receives.",
            ),
            "verified": st.column_config.TextColumn("Verified", disabled=True),
            "headline": st.column_config.TextColumn("Headline", width="medium"),
        },
    )
    # Persist grid edits so they survive a rerun instead of living only in widget state.
    st.session_state.contacts_df = edited

    final_contacts = edited.to_dict("records")
    final_contacts = [c for c in final_contacts if str(c.get("email", "")).strip()]
    total_contacts = len(final_contacts)

    if total_contacts != len(edited):
        st.warning(f"{len(edited) - total_contacts} contact(s) have no address and will be skipped.")

    with st.expander("Fallback subject and body (used for any persona without generated copy)"):
        subject_template = st.text_input(
            "Subject", value=f"Opportunity at {target_company or 'your team'} - {{firstname}}"
        )
        body_template = st.text_area(
            "Body", value="Dear {firstname},\n\nI hope you are doing well.\n\n", height=200
        )

    st.markdown("---")
    render_dispatch_step(final_contacts, total_contacts, subject_template, body_template)


def render_dispatch_step(final_contacts, total_contacts, subject_template, body_template):
    st.subheader("4 · Send")

    available_resumes = list_resume_variants()
    attach_resume = st.checkbox("Attach a resume", value=bool(available_resumes))
    pdf_payload = None
    if attach_resume and available_resumes:
        selected_attachment = st.selectbox(
            "Resume to attach", options=available_resumes,
            format_func=lambda value: value.replace(".pdf", ""),
        )
        pdf_payload = build_resume_path(selected_attachment)
    elif attach_resume:
        st.warning("No resumes uploaded yet — add one in Settings.")

    dispatch_mode = st.radio("Dispatch mode", ["Immediate Send", "Save to Gmail Drafts"], horizontal=True)
    immediate = dispatch_mode == "Immediate Send"

    st.session_state.delay = st.number_input(
        "Delay between emails (seconds)", min_value=0.0, max_value=60.0,
        value=float(st.session_state.delay), step=0.5,
    )

    if not Settings.SENDER_EMAIL or not Settings.SENDER_PASSWORD:
        st.error("Add your Gmail credentials in Settings first.")
        return

    if total_contacts == 0:
        st.warning("No contacts with addresses to send to.")
        return

    risky = [
        contact for contact in final_contacts
        if st.session_state.verification_results.get(contact.get("email"), {}).get("status") == email_verifier.INVALID
    ]
    if risky:
        st.error(
            f"{len(risky)} address(es) failed verification and will bounce. "
            "Fix or remove them before sending — bounces damage your sender reputation."
        )
        if not st.checkbox("Send anyway, I understand the risk"):
            return

    sent_today = st.session_state.db.count_sends_since(datetime.date.today().strftime("%Y-%m-%d 00:00:00"))
    if immediate and sent_today + total_contacts > Settings.DAILY_SEND_LIMIT:
        st.error(
            f"This campaign would put you at {sent_today + total_contacts} sends today, past the "
            f"{Settings.DAILY_SEND_LIMIT} guard. Gmail suspends accounts that push their daily cap."
        )
        return

    if st.session_state.send_index == 0:
        st.info(f"{total_contacts} email(s) queued.")
        label = "Send first email (verify it looks right)" if immediate else "Draft first email"
        if st.button(label, type="primary"):
            _dispatch_first(final_contacts, subject_template, body_template, pdf_payload, immediate)

    elif st.session_state.send_index == 1 and total_contacts > 1:
        first_target = final_contacts[0].get("email")
        verb = "sent to" if immediate else "drafted for"
        st.success(f"First email {verb} **{first_target}**. Check it, then continue.")

        cont_col, abort_col = st.columns(2)
        with cont_col:
            remaining = total_contacts - 1
            label = f"Send remaining {remaining}" if immediate else f"Draft remaining {remaining}"
            if st.button(label, type="primary", use_container_width=True):
                _dispatch_rest(final_contacts, subject_template, body_template, pdf_payload, immediate)
        with abort_col:
            if st.button("Abort campaign", use_container_width=True):
                st.session_state.send_index = 0
                st.session_state.active_campaign_id = None
                st.warning("Aborted. Nothing further was sent.")

    else:
        st.success("Campaign dispatched. See History for the log.")
        again_col, fresh_col = st.columns(2)
        if again_col.button("Same drafts, new contacts", use_container_width=True,
                            help="Keeps this company and its drafts; clears the contact list."):
            st.session_state.send_index = 0
            st.session_state.active_campaign_id = None
            st.session_state.contacts_df = None
            st.session_state.verification_results = {}
            st.rerun()
        fresh_col.button("New application", type="primary", use_container_width=True,
                         help="Clears everything and starts a fresh application.",
                         on_click=start_new_application, kwargs={"save_first": True})


def _dispatch_first(final_contacts, subject_template, body_template, pdf_payload, immediate):
    db = st.session_state.db
    contact = final_contacts[0]
    subject, body = resolve_message(contact, subject_template, body_template)
    contact = dict(contact, emailBody=body)

    with st.spinner("Processing first email..."):
        campaign_id = db.create_campaign(st.session_state.target_company or "Unknown", subject, len(final_contacts))
        st.session_state.active_campaign_id = campaign_id

        sender = EmailSender(
            Settings.SENDER_EMAIL, Settings.SENDER_PASSWORD,
            Settings.SMTP_SERVER, Settings.SMTP_PORT, Settings.IMAP_SERVER, Settings.IMAP_PORT,
        )
        with sender.session():
            if immediate:
                success, error_message = sender.send_single_email(contact, subject, pdf_payload)
                status = "Success"
            else:
                success, error_message = sender.save_to_drafts(contact, subject, pdf_payload)
                status = "Drafted"

    db.log_email_sent(
        campaign_id, contact.get("fullName", ""), contact.get("email", ""),
        status if success else "Failed", "" if success else error_message,
        contact.get("persona", ""), sender.last_message_id,
    )

    if success:
        st.session_state.send_index = 1
        st.rerun()
    else:
        st.error(f"Failed: {error_message}")


def _dispatch_rest(final_contacts, subject_template, body_template, pdf_payload, immediate):
    db = st.session_state.db
    campaign_id = st.session_state.active_campaign_id

    # Anything already logged for this campaign is skipped, so a rerun or a browser
    # refresh mid-campaign can't send the same person twice.
    already_sent = db.get_sent_recipients(campaign_id)

    sender = EmailSender(
        Settings.SENDER_EMAIL, Settings.SENDER_PASSWORD,
        Settings.SMTP_SERVER, Settings.SMTP_PORT, Settings.IMAP_SERVER, Settings.IMAP_PORT,
    )

    progress = st.progress(0.0)
    with st.status("Processing remaining emails...", expanded=True) as status_box:
        with sender.session():
            queue = final_contacts[1:]
            for index, contact in enumerate(queue, 1):
                address = contact.get("email", "")
                if address in already_sent:
                    st.write(f"Skipping {address} — already processed in this campaign.")
                    progress.progress(index / len(queue))
                    continue

                subject, body = resolve_message(contact, subject_template, body_template)
                contact = dict(contact, emailBody=body)

                st.write(f"{address} ({contact.get('persona', '')})")
                if immediate:
                    success, error_message = sender.send_single_email(contact, subject, pdf_payload)
                    status_value = "Success"
                else:
                    success, error_message = sender.save_to_drafts(contact, subject, pdf_payload)
                    status_value = "Drafted"

                db.log_email_sent(
                    campaign_id, contact.get("fullName", ""), address,
                    status_value if success else "Failed", "" if success else error_message,
                    contact.get("persona", ""), sender.last_message_id,
                )
                if not success:
                    st.write(f"   Failed: {error_message}")
                    if "Authentication failed" in error_message:
                        status_box.update(label="Stopped: credentials rejected.", state="error")
                        return

                progress.progress(index / len(queue))
                if index < len(queue):
                    time.sleep(st.session_state.delay)

        st.session_state.send_index = len(final_contacts)
        status_box.update(label="All emails processed.", state="complete", expanded=False)
    st.balloons()


# ----------------------------------------------------------------------
# Library page
# ----------------------------------------------------------------------

def render_library_page():
    st.header("Library")
    st.caption("Every successful generation is saved here so you never pay for the same request twice.")

    all_runs = st.session_state.db.get_ai_generations(limit=250)
    if not all_runs:
        st.info("Nothing saved yet.")
        return

    filter_col, search_col = st.columns([1, 2])
    with filter_col:
        st.selectbox("Type", options=["All", "outreach", "cover_letter", "custom_task"],
                     format_func=lambda value: RUN_TYPE_LABELS.get(value, value),
                     key="saved_run_filter_type")
    with search_col:
        st.text_input("Filter by company", key="saved_run_filter_company")

    company_filter = st.session_state.saved_run_filter_company.strip().lower()
    type_filter = st.session_state.saved_run_filter_type

    filtered_runs = [
        run for run in all_runs
        if (type_filter == "All" or run["run_type"] == type_filter)
        and (not company_filter or company_filter in (run["company_name"] or "").lower())
    ]

    if not filtered_runs:
        st.warning("No saved runs match those filters.")
        return

    st.dataframe(
        pd.DataFrame([{
            "ID": run["id"],
            "Saved": run["timestamp"],
            "Type": RUN_TYPE_LABELS.get(run["run_type"], run["run_type"]),
            "Company": run["company_name"],
            "Resume": (run["resume_name"] or "").replace(".pdf", ""),
            "Tone": run["tone"],
        } for run in filtered_runs]),
        width="stretch", hide_index=True,
    )

    options = [run["id"] for run in filtered_runs]
    if st.session_state.saved_run_selection not in options:
        st.session_state.saved_run_selection = options[0]

    labels = {run["id"]: f"#{run['id']} · {run['timestamp']} · {run['company_name']} · "
                         f"{RUN_TYPE_LABELS.get(run['run_type'], run['run_type'])}"
              for run in filtered_runs}

    st.selectbox("Inspect a saved run", options=options, key="saved_run_selection",
                 format_func=lambda run_id: labels.get(run_id, str(run_id)))

    selected_run = st.session_state.db.get_ai_generation_by_id(st.session_state.saved_run_selection)
    if not selected_run:
        st.warning("That run could not be loaded.")
        return

    action_col1, action_col2 = st.columns(2)
    action_col1.button(
        "Load into Generate", type="primary", use_container_width=True,
        on_click=request_load, args=(selected_run, f"Loaded saved run #{selected_run['id']}."),
    )

    with action_col2:
        # Two-step delete — the old version removed the record on a single click.
        if st.session_state.confirm_delete == selected_run["id"]:
            st.warning("Delete this run permanently?")
            yes, no = st.columns(2)
            if yes.button("Yes, delete", use_container_width=True):
                if st.session_state.db.delete_ai_generation(selected_run["id"]):
                    st.session_state.confirm_delete = None
                    st.session_state.saved_run_selection = None
                    st.rerun()
                else:
                    st.error("Could not delete that run.")
            if no.button("Cancel", use_container_width=True):
                st.session_state.confirm_delete = None
                st.rerun()
        elif st.button("Delete this run", use_container_width=True):
            st.session_state.confirm_delete = selected_run["id"]
            st.rerun()

    st.markdown("---")
    with st.expander("Saved inputs"):
        st.text_input("Company", value=selected_run["company_name"], disabled=True)
        st.text_area("Job description", value=selected_run["jd_text"], height=200, disabled=True)
        if selected_run["custom_questions"]:
            label = "Task instruction" if selected_run["run_type"] == "custom_task" else "Application questions"
            st.text_area(label, value=selected_run["custom_questions"], height=120, disabled=True)

    with st.expander("Exact prompt sent"):
        st.code(selected_run["prompt_text"] or "(not recorded)", language="markdown")

    if selected_run["run_type"] == "outreach":
        variants = st.session_state.db.get_generation_variants(selected_run["id"])
        if not variants:
            variants = [{
                "persona": "Saved draft",
                "linkedin_note": selected_run["linkedin_note"],
                "email_subject": selected_run["email_subject"],
                "email_body": selected_run["email_body"],
            }]
        for variant in variants:
            with st.expander(variant["persona"], expanded=len(variants) == 1):
                st.text_area("LinkedIn note", value=variant["linkedin_note"], height=100, disabled=True,
                             key=f"lib_note_{selected_run['id']}_{variant['persona']}")
                st.text_input("Subject", value=variant["email_subject"], disabled=True,
                              key=f"lib_subj_{selected_run['id']}_{variant['persona']}")
                st.text_area("Body", value=variant["email_body"], height=260, disabled=True,
                             key=f"lib_body_{selected_run['id']}_{variant['persona']}")
        if selected_run["application_answers"]:
            with st.expander("Application answers"):
                for item in selected_run["application_answers"]:
                    st.markdown(f"**{item.get('question', '')}**")
                    st.write(item.get("answer", ""))
    else:
        label = "Cover letter" if selected_run["run_type"] == "cover_letter" else "Custom task output"
        st.text_area(label, value=selected_run["cover_letter"], height=400, disabled=True,
                     key=f"lib_out_{selected_run['id']}")


# ----------------------------------------------------------------------
# Pipeline page
# ----------------------------------------------------------------------

def render_pipeline_page():
    st.header("Pipeline")
    st.caption("Everyone you have contacted, and where they stand. Move people along as they reply.")

    leads = st.session_state.db.get_all_leads()
    if not leads:
        st.info("No outreach logged yet.")
        return

    stages = [stage for stage in DBManager.LEAD_STAGES if stage != "Failed"]

    counts = {stage: 0 for stage in stages}
    for lead in leads:
        if lead["Status"] in counts:
            counts[lead["Status"]] += 1

    metric_columns = st.columns(len(stages))
    for column, stage in zip(metric_columns, stages):
        column.metric(stage, counts[stage])

    st.markdown("---")

    company_filter = st.text_input("Filter by company", key="pipeline_company_filter").strip().lower()
    visible = [
        lead for lead in leads
        if not company_filter or company_filter in (lead["Company"] or "").lower()
    ]

    if not visible:
        st.warning("No leads match that filter.")
        return

    for stage in stages:
        stage_leads = [lead for lead in visible if lead["Status"] == stage]
        if not stage_leads:
            continue

        with st.expander(f"{stage} ({len(stage_leads)})", expanded=stage in ("Replied", "Interviewing")):
            for lead in stage_leads:
                info_col, action_col = st.columns([3, 2])
                headline = f"**{lead['Name'] or lead['Email']}** · {lead['Company'] or 'Unknown'}"
                if lead["Persona"]:
                    headline += f" · _{lead['Persona']}_"
                info_col.markdown(headline)
                info_col.caption(f"{lead['Email']} · {lead['Date']}")

                new_stage = action_col.selectbox(
                    "Stage", options=stages,
                    index=stages.index(stage),
                    key=f"lead_stage_{lead['ID']}",
                    label_visibility="collapsed",
                )
                if new_stage != stage:
                    st.session_state.db.update_lead_status(lead["ID"], new_stage)
                    st.rerun()


# ----------------------------------------------------------------------
# History page
# ----------------------------------------------------------------------

def _followup_settings():
    return (
        st.session_state.followup_wait_days,
        st.session_state.followup_max,
        st.session_state.followup_gap_days,
        st.session_state.followup_max_age_days,
    )


@st.cache_data(ttl=120, show_spinner=False)
def _count_followups_due(wait_days, max_followups, gap_days, max_age_days, _nonce):
    """Cached so the sidebar badge doesn't re-query on every keystroke."""
    return len(DBManager().get_followups_due(wait_days, max_followups, gap_days, max_age_days))


def followups_due_count():
    return _count_followups_due(*_followup_settings(), st.session_state.followup_nonce)


def run_reply_scan(addresses=None, since_days=21):
    """Check the mailbox for replies and bounces, and update the pipeline."""
    if not (Settings.SENDER_EMAIL and Settings.SENDER_PASSWORD):
        return None

    db = st.session_state.db
    addresses = addresses if addresses is not None else db.get_outstanding_recipients()
    if not addresses:
        return {"replies": 0, "bounces": 0}

    tracker = ReplyTracker(
        Settings.SENDER_EMAIL, Settings.SENDER_PASSWORD,
        Settings.IMAP_SERVER, Settings.IMAP_PORT,
    )
    found = tracker.scan(addresses, since_days=since_days)

    for address, stamp in found["replies"].items():
        db.mark_replied(address, stamp)
    for address, reason in found["bounces"].items():
        db.mark_bounced(address, f"Bounced: {reason}")

    st.session_state.followup_nonce += 1
    st.session_state.last_reply_scan = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    return {"replies": len(found["replies"]), "bounces": len(found["bounces"])}


def render_followups_page():
    st.header("Follow-ups")
    st.caption("People who haven't replied yet. Most answers come from the second touch, not the first.")

    if not (Settings.SENDER_EMAIL and Settings.SENDER_PASSWORD):
        st.error("Add your Gmail credentials in Settings to use follow-ups.")
        return

    with st.expander("Timing"):
        col1, col2, col3, col4 = st.columns(4)
        # Explicit value=, and no key= on the widget. Passing a key without a value
        # makes number_input fall back to min_value and overwrite the seeded default,
        # which silently rewrote these to 1/1/1/3 and changed which contacts were due.
        st.session_state.followup_wait_days = col1.number_input(
            "Wait days before nudging", 1, 30, value=int(st.session_state.followup_wait_days),
            help="How long to wait after the original email before nudging.",
        )
        st.session_state.followup_max = col2.number_input(
            "Max follow-ups each", 1, 5, value=int(st.session_state.followup_max),
            help="Stop after this many nudges per contact.",
        )
        st.session_state.followup_gap_days = col3.number_input(
            "Days between nudges", 1, 30, value=int(st.session_state.followup_gap_days),
        )
        st.session_state.followup_max_age_days = col4.number_input(
            "Ignore older than (days)", 3, 180, value=int(st.session_state.followup_max_age_days),
            help="Never resurrect very old threads.",
        )

    wait_days, max_followups, gap_days, max_age_days = _followup_settings()
    due = st.session_state.db.get_followups_due(wait_days, max_followups, gap_days, max_age_days)

    scan_col, info_col = st.columns([1, 2])
    with scan_col:
        if st.button("Check for replies", use_container_width=True,
                     help="Scans your inbox so nobody who already answered gets chased."):
            with st.spinner("Checking your inbox..."):
                outcome = run_reply_scan({item["email"] for item in due} or None)
            if outcome is None:
                st.error("Mailbox credentials are missing.")
            else:
                # Stash it: st.rerun() discards anything written before it, so a
                # success message shown here would never reach the screen.
                st.session_state.flash_message = (
                    f"Inbox checked — {outcome['replies']} reply(ies) and "
                    f"{outcome['bounces']} bounce(s) found."
                )
                st.rerun()
    with info_col:
        if st.session_state.flash_message:
            st.success(st.session_state.flash_message)
            st.session_state.flash_message = ""
        elif st.session_state.last_reply_scan:
            st.caption(f"Inbox last checked {st.session_state.last_reply_scan}.")
        else:
            st.caption("Inbox not checked yet this session.")

    if not due:
        st.success("Nothing due. Everyone recent has either replied or is still inside the waiting window.")
        return

    st.warning(
        f"**{len(due)}** contact(s) are due a follow-up. "
        "Check for replies first if you haven't today — it removes anyone who already answered."
    )

    # Copy is generated once per company+persona, not per person, so a ten-person
    # campaign costs one call rather than ten.
    groups = {}
    for item in due:
        groups.setdefault((item["company"], item["persona"] or DEFAULT_PERSONA), []).append(item)

    selected = []
    for (company, persona), items in groups.items():
        key = f"{company}::{persona}"
        with st.container(border=True):
            st.markdown(f"**{company}** · _{persona}_ · {len(items)} contact(s)")

            body = st.session_state.followup_drafts.get(key, "")
            if not body:
                if st.button("Write follow-up", key=f"gen_{key}", type="primary"):
                    original = _original_body_for(company, persona)
                    # Ground the nudge in the resume, or the model will happily invent
                    # projects and metrics that were never in it.
                    resume_text = get_resume_text(
                        build_resume_path(st.session_state.ai_selected_resume_name)
                    )
                    with st.spinner("Writing..."):
                        result = st.session_state.ai.generate_followup(
                            company, persona, original, st.session_state.ai_tone,
                            followup_number=min(item["followup_count"] for item in items) + 1,
                            resume_text=resume_text,
                        )
                    if "error" in result:
                        st.error(result["error"])
                    else:
                        st.session_state.followup_drafts[key] = result["followup"]
                        st.rerun()
            else:
                st.session_state.followup_drafts[key] = st.text_area(
                    "Follow-up message", value=body, height=170, key=f"fu_body_{key}",
                )
                subject = st.text_input(
                    "Subject", value=f"Re: {items[0]['original_subject'].replace('{firstname}', '').strip(' -')}",
                    key=f"fu_subj_{key}",
                    help="Sent as a reply in the original thread, so 'Re:' keeps it tidy.",
                )

                chosen = st.multiselect(
                    "Send to", options=[item["email"] for item in items],
                    default=[item["email"] for item in items], key=f"fu_to_{key}",
                )
                for item in items:
                    if item["email"] in chosen:
                        selected.append((item, st.session_state.followup_drafts[key], subject))

            for item in items:
                threaded = "↩ threads under original" if item["message_id"] else "new thread"
                st.caption(f"· {item['name'] or item['email']} — sent {item['sent_at'][:10]} · {threaded}")

    st.markdown("---")
    if not selected:
        st.info("Write a follow-up above to enable sending.")
        return

    if st.button(f"Send {len(selected)} follow-up(s)", type="primary"):
        _send_followups(selected)


def _original_body_for(company, persona):
    """Best available copy of what was originally sent, to give the model context."""
    runs = st.session_state.db.get_ai_generations(limit=60, run_type="outreach")
    for run in runs:
        if (run["company_name"] or "").strip().lower() == company.strip().lower():
            for variant in st.session_state.db.get_generation_variants(run["id"]):
                if variant["persona"] == persona:
                    return variant["email_body"]
            return run["email_body"]
    return ""


def _send_followups(selected):
    db = st.session_state.db
    sender = EmailSender(
        Settings.SENDER_EMAIL, Settings.SENDER_PASSWORD,
        Settings.SMTP_SERVER, Settings.SMTP_PORT, Settings.IMAP_SERVER, Settings.IMAP_PORT,
    )

    sent = failed = 0
    progress = st.progress(0.0)
    with st.status("Sending follow-ups...", expanded=True) as status_box:
        with sender.session():
            for index, (item, body, subject) in enumerate(selected, 1):
                contact = {
                    "email": item["email"],
                    "fullName": item["name"] or "",
                    "firstName": (item["name"] or "").split()[0] if item["name"] else "",
                    "lastName": " ".join((item["name"] or "").split()[1:]),
                }
                contact["emailBody"] = EmailGenerator.personalize(body, contact)
                line = EmailGenerator.personalize(subject, contact)

                st.write(f"{item['email']} ({item['company']})")
                ok, error_message = sender.send_single_email(
                    contact, line, None, in_reply_to=item["message_id"] or None
                )
                if ok:
                    db.mark_followup_sent(item["id"])
                    sent += 1
                else:
                    st.write(f"   Failed: {error_message}")
                    failed += 1
                    if "Authentication failed" in error_message:
                        status_box.update(label="Stopped: credentials rejected.", state="error")
                        return

                progress.progress(index / len(selected))
                if index < len(selected):
                    time.sleep(st.session_state.delay)

        status_box.update(label=f"Sent {sent}, failed {failed}.", state="complete", expanded=False)

    st.session_state.followup_drafts = {}
    st.session_state.followup_nonce += 1
    if sent:
        st.balloons()
    st.rerun()


def render_history_page():
    st.header("History")
    history_data = st.session_state.db.get_campaign_history()
    if not history_data:
        st.info("No campaigns logged yet.")
        return

    frame = pd.DataFrame(history_data)

    total_sent = int(frame["Successful"].sum())
    total_failed = int(frame["Failed"].sum())
    attempted = total_sent + total_failed
    col1, col2, col3 = st.columns(3)
    col1.metric("Campaigns", len(frame))
    col2.metric("Delivered", total_sent)
    col3.metric("Bounce / failure rate", f"{(total_failed / attempted * 100):.0f}%" if attempted else "—")

    st.markdown("### By company")
    grouped = frame.groupby("Target Company").agg(
        {"Total Target": "sum", "Successful": "sum", "Failed": "sum"}
    ).reset_index()
    st.dataframe(grouped, width="stretch", hide_index=True)

    st.markdown("### All campaigns")
    st.dataframe(frame, width="stretch", hide_index=True)

    st.download_button(
        "Download CSV", data=frame.to_csv(index=False).encode("utf-8"),
        file_name="outreach_history.csv", mime="text/csv",
    )

    st.markdown("---")
    selected_campaign = st.selectbox("Recipients for campaign", options=frame["Campaign ID"].tolist())
    if selected_campaign:
        emails = st.session_state.db.get_emails_for_campaign(selected_campaign)
        st.dataframe(pd.DataFrame(emails), width="stretch", hide_index=True)


# ----------------------------------------------------------------------
# Settings page
# ----------------------------------------------------------------------

def render_settings_page():
    st.header("Settings")

    profile_tab, creds_tab, resumes_tab = st.tabs(["Your profile", "Credentials", "Resumes"])

    with profile_tab:
        st.caption("This is who the emails come from. It fills your signature and grounds every AI prompt.")
        profile = user_profile.load_profile()

        col1, col2 = st.columns(2)
        with col1:
            full_name = st.text_input("Full name", value=profile["full_name"])
            phone = st.text_input("Phone", value=profile["phone"])
            email = st.text_input("Contact email", value=profile["email"])
        with col2:
            headline = st.text_input("Headline", value=profile["headline"],
                                     placeholder="ML Engineer · LLMs and applied NLP")
            target_roles = st.text_input("Target roles", value=profile["target_roles"],
                                         placeholder="ML Engineer, Data Scientist")

        st.markdown("**Links**")
        # Render every link the profile has, not a fixed three — capping the list
        # silently dropped any extra profile (Kaggle, a portfolio) on the next save.
        links = {}
        existing = list(profile["links"].items())
        for row_start in range(0, len(existing), 3):
            row = existing[row_start:row_start + 3]
            columns = st.columns(3)
            for column, (label, value) in zip(columns, row):
                links[label] = column.text_input(label, value=value, key=f"link_{label}")

        new_label_col, new_url_col = st.columns(2)
        new_label = new_label_col.text_input("Add a link — label", placeholder="Kaggle")
        new_url = new_url_col.text_input("Add a link — URL", placeholder="https://...")
        if new_label.strip() and new_url.strip():
            links[new_label.strip()] = new_url.strip()

        # Dropping a URL removes that link entirely.
        links = {label: url for label, url in links.items() if url.strip()}

        highlights_text = st.text_area(
            "Achievements to lean on (one per line)",
            value="\n".join(profile["highlights"]),
            height=120,
            help="Injected into every prompt so the AI cites real accomplishments instead of inventing them.",
        )
        avoid = st.text_input("Never say", value=profile["avoid"],
                              placeholder="e.g. do not call me passionate or a rockstar")

        if st.button("Save profile", type="primary"):
            user_profile.save_profile({
                "full_name": full_name,
                "headline": headline,
                "phone": phone,
                "email": email,
                "links": links,
                "highlights": [line.strip() for line in highlights_text.splitlines() if line.strip()],
                "target_roles": target_roles,
                "avoid": avoid,
            })
            st.success("Profile saved.")

        signature = user_profile.build_html_signature()
        if signature:
            with st.expander("Signature preview"):
                st.markdown(signature, unsafe_allow_html=True)

    with creds_tab:
        st.caption("Stored in a local .env file. The Gmail password must be an App Password, not your login.")
        # Masked rather than pre-filled: the old version echoed the real secrets into
        # the page on every render.
        has_email = bool(Settings.SENDER_EMAIL)
        new_email = st.text_input("Gmail address", value=Settings.SENDER_EMAIL)
        new_password = st.text_input(
            "Gmail App Password", value="", type="password",
            placeholder="•••••••• (saved)" if Settings.SENDER_PASSWORD else "Required to send",
        )
        new_key = st.text_input(
            "Gemini API key", value="", type="password",
            placeholder="•••••••• (saved)" if Settings.GEMINI_API_KEY else "Required to generate",
        )

        if st.button("Save credentials", type="primary"):
            if new_email and not Validators.validate_email(new_email):
                st.error("That doesn't look like a valid email address.")
            else:
                Settings.save_credentials(
                    new_email,
                    new_password or Settings.SENDER_PASSWORD,
                    new_key or Settings.GEMINI_API_KEY,
                )
                st.session_state.ai = AIAssistant()
                st.success("Saved.")
                st.rerun()

        if has_email:
            st.caption(f"Currently sending as **{Settings.SENDER_EMAIL}** · model `{Settings.GEMINI_MODEL}`")

    with resumes_tab:
        available_resumes = list_resume_variants()
        if available_resumes:
            st.caption(f"{len(available_resumes)} variant(s) stored.")
            for resume_name in available_resumes:
                name_col, action_col = st.columns([4, 1])
                name_col.write(f"📄 {resume_name.replace('.pdf', '')}")
                delete_key = f"resume::{resume_name}"
                if st.session_state.confirm_delete == delete_key:
                    if action_col.button("Confirm", key=f"confirm_{resume_name}"):
                        try:
                            os.remove(build_resume_path(resume_name))
                        except OSError as exc:
                            st.error(f"Could not delete: {exc}")
                        if st.session_state.ai_selected_resume_name == resume_name:
                            st.session_state.ai_selected_resume_name = ""
                        st.session_state.confirm_delete = None
                        st.rerun()
                elif action_col.button("🗑️", key=f"delete_{resume_name}", help=f"Delete {resume_name}"):
                    st.session_state.confirm_delete = delete_key
                    st.rerun()
        else:
            st.warning("No resumes uploaded yet.")

        st.markdown("---")
        variant_name = st.text_input("Variant name", placeholder="Data_Engineer")
        resume_file = st.file_uploader("Upload PDF", type=["pdf"])
        if st.button("Save variant") and resume_file and variant_name:
            safe_name = "".join(
                char for char in variant_name if char.isalnum() or char in (" ", "_", "-")
            ).strip().replace(" ", "_") or "default_variant"
            target_path = os.path.join(Settings.RESUMES_DIR, f"{safe_name}.pdf")

            if os.path.exists(target_path) and st.session_state.confirm_delete != f"overwrite::{safe_name}":
                st.session_state.confirm_delete = f"overwrite::{safe_name}"
                st.warning(f"'{safe_name}' already exists. Click Save variant again to overwrite it.")
            else:
                with open(target_path, "wb") as handle:
                    handle.write(resume_file.getbuffer())
                st.session_state.confirm_delete = None
                st.success(f"Saved '{safe_name}'.")
                st.rerun()


# ----------------------------------------------------------------------

PAGE_RENDERERS = {
    "Generate": render_generate_page,
    "Outreach": render_outreach_page,
    "Follow-ups": render_followups_page,
    "Library": render_library_page,
    "Pipeline": render_pipeline_page,
    "History": render_history_page,
    "Settings": render_settings_page,
}


def _go_to_followups():
    st.session_state.page = "Follow-ups"
    st.session_state.morning_prompt_dismissed = datetime.date.today().isoformat()


def _dismiss_morning_prompt():
    st.session_state.morning_prompt_dismissed = datetime.date.today().isoformat()


def render_morning_prompt():
    """Once a day, after 8am, surface the follow-up queue without being asked.

    The app only runs when it is opened, so this is the closest thing to a scheduled
    reminder: the first time you open it on a working morning, the queue comes to you.
    """
    now = datetime.datetime.now()
    today = now.date().isoformat()

    if now.hour < MORNING_PROMPT_HOUR or st.session_state.morning_prompt_dismissed == today:
        return
    if st.session_state.page == "Follow-ups":
        return

    try:
        due = followups_due_count()
    except Exception as exc:
        logger.error(f"Could not count follow-ups due: {exc}")
        return

    if not due:
        return

    banner = st.container(border=True)
    message_col, action_col, dismiss_col = banner.columns([4, 1, 1])
    message_col.markdown(
        f"**☕ Good morning — {due} follow-up(s) are due.** "
        "Contacts who haven't replied since your last send."
    )
    action_col.button("Review", type="primary", use_container_width=True, on_click=_go_to_followups)
    dismiss_col.button("Later", use_container_width=True, on_click=_dismiss_morning_prompt)


def main():
    # Must happen before any widget exists, since it writes widget-backed state.
    apply_pending_load()

    render_sidebar()
    render_morning_prompt()

    # Only the active page renders. Streamlit executes every st.tabs body on every
    # rerun, so the old four-tab layout paid for the saved-runs query and the resume
    # parse even when you were looking at History.
    PAGE_RENDERERS[st.session_state.page]()


if __name__ == "__main__":
    main()
