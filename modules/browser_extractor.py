"""
LinkedIn profile name extraction.

Working paths, in order of preference:
  * read_open_browser_tabs() — reads the tab titles of the browser windows you already
    have open, via Windows UI Automation. Your normal, already-logged-in Brave. No
    debug port, no separate profile, no setup.
  * extract_from_tabs_screenshot() — reads names out of a screenshot via Gemini vision.
  * extract_from_clipboard() — names pasted by hand.

Why UI Automation rather than the DevTools protocol: since version 136, Chromium-based
browsers deliberately ignore --remote-debugging-port on the default profile, so CDP can
only ever see a throwaway profile that is not signed into LinkedIn. UI Automation reads
the same window titles the taskbar does — it needs no flags, works against the real
signed-in browser, and cannot see page content, only tab titles.
"""
import json
import logging
import re
import sys
import time

import google.generativeai as genai
from PIL import Image

from config.setting import Settings

logger = logging.getLogger(__name__)


class BrowserNotAvailable(RuntimeError):
    """Raised when no debuggable browser is listening, with instructions for the user."""


class LinkedInExtractor:
    """Extract names from LinkedIn profile tabs"""

    def __init__(self, progress_callback=None):
        self.contacts = []
        self.progress_callback = progress_callback

    def _log_progress(self, message):
        """Log progress and call callback"""
        logger.info(message)
        if self.progress_callback:
            self.progress_callback(message)

    # ------------------------------------------------------------------
    # Name cleaning
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_extracted_name(raw_name):
        """Clean model/OCR/tab-title output into a stable contact name."""
        if not raw_name:
            return ""

        cleaned = raw_name.strip()
        # Unread-count prefixes Chrome shows in tab titles, e.g. "(12) Jane Doe | LinkedIn"
        cleaned = re.sub(r"^\(\d+\)\s*", "", cleaned)
        cleaned = re.sub(r"\s*[|\-–—]\s*LinkedIn.*$", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"^[-*\d\.\)\s]+", "", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;:-")

        if not cleaned:
            return ""

        lowered = cleaned.lower()
        invalid_tokens = {
            "linkedin",
            "home",
            "feed",
            "jobs",
            "messaging",
            "notifications",
            "me",
            "search",
            "my network",
            "new tab",
        }
        if lowered in invalid_tokens:
            return ""

        # A profile name needs at least two characters; "Li" and "Ng" are real names,
        # so only reject single characters rather than anything under three.
        if len(cleaned) < 2:
            return ""

        return cleaned

    @staticmethod
    def _split_title(title):
        """Split a LinkedIn tab title into (name, headline).

        Titles come in a few shapes:
            "Jane Doe | LinkedIn"
            "(3) Jane Doe | LinkedIn"
            "Jane Doe - Staff Engineer - Acme | LinkedIn"
        """
        if not title:
            return "", ""

        stripped = re.sub(r"^\(\d+\)\s*", "", title.strip())
        stripped = re.sub(r"\s*\|\s*LinkedIn\s*$", "", stripped, flags=re.IGNORECASE)

        parts = [part.strip() for part in re.split(r"\s+[-–—]\s+", stripped) if part.strip()]
        if not parts:
            return "", ""
        return parts[0], " - ".join(parts[1:])

    @staticmethod
    def _dedupe_contacts(entries):
        """Deduplicate contacts by name while preserving original order."""
        seen = set()
        contacts = []
        for entry in entries:
            name = entry["fullName"] if isinstance(entry, dict) else entry
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            contacts.append(entry if isinstance(entry, dict) else {"fullName": name, "headline": ""})
        return contacts

    def _parse_screenshot_model_response(self, response_text):
        """Parse the vision model response into a cleaned list of names."""
        if not response_text:
            return []

        cleaned_text = response_text.replace("```json", "").replace("```", "").strip()
        candidate_names = []

        try:
            payload = json.loads(cleaned_text)
            if isinstance(payload, list):
                candidate_names = payload
            elif isinstance(payload, dict):
                candidate_names = payload.get("names", [])
        except json.JSONDecodeError:
            candidate_names = [line.strip() for line in cleaned_text.splitlines() if line.strip()]

        normalized_names = []
        for item in candidate_names:
            if isinstance(item, dict):
                raw_name = item.get("name", "")
            else:
                raw_name = str(item)

            normalized = self._normalize_extracted_name(raw_name)
            if normalized:
                normalized_names.append(normalized)

        return normalized_names

    # ------------------------------------------------------------------
    # Reading the tabs you already have open (Windows UI Automation)
    # ------------------------------------------------------------------

    # Brave appends this to tab titles when its memory indicator is on.
    _MEMORY_SUFFIX = re.compile(r"\s*[-–]\s*Memory usage\s*[-–].*$", re.IGNORECASE)

    # LinkedIn pages that are not a person's profile.
    _NON_PROFILE_TITLES = {
        "feed", "jobs", "messaging", "notifications", "my network", "search",
        "linkedin", "home", "sales navigator", "linkedin learning", "groups", "events",
    }

    @staticmethod
    def is_browser_available():
        """Whether reading open tabs is possible on this machine.

        UI Automation is Windows-only, so this is False on Linux/macOS and inside Docker.
        """
        if not sys.platform.startswith("win"):
            return False
        try:
            import uiautomation  # noqa: F401
            return True
        except Exception:
            return False

    @classmethod
    def _clean_tab_title(cls, title):
        """Strip the decorations Chromium and Brave add to tab titles."""
        cleaned = (title or "").strip()
        cleaned = cls._MEMORY_SUFFIX.sub("", cleaned)
        cleaned = re.sub(r"^\(\d[\d,]*\)\s*", "", cleaned)  # unread counts
        return cleaned.strip()

    @classmethod
    def _looks_like_profile_tab(cls, title):
        """Decide whether a LinkedIn tab title belongs to a person's profile.

        Only titles are available for background tabs — there is no URL to check — so
        this filters on the shapes LinkedIn actually uses. Anything questionable is kept
        and shown in the review grid rather than silently dropped.
        """
        cleaned = cls._clean_tab_title(title)
        if not re.search(r"\|\s*LinkedIn\s*$", cleaned, re.IGNORECASE):
            return False

        body = re.sub(r"\s*\|\s*LinkedIn\s*$", "", cleaned, flags=re.IGNORECASE).strip()
        if not body:
            return False

        if body.casefold() in cls._NON_PROFILE_TITLES:
            return False

        # Company pages look like "PURE Insurance: People" or "Acme: Overview".
        if ":" in body:
            return False

        # Search-result and hashtag tabs.
        if body.startswith("#") or '"' in body:
            return False

        return True

    def read_open_browser_tabs(self):
        """Read LinkedIn profile names from the browser windows you already have open.

        Uses Windows UI Automation against the real, signed-in browser. Returns a list
        of {"fullName", "headline"} dicts. Raises BrowserNotAvailable when the platform
        or dependency cannot support it.
        """
        if not sys.platform.startswith("win"):
            raise BrowserNotAvailable(
                "Reading open browser tabs uses Windows UI Automation, which is only "
                "available on Windows. Use the screenshot or manual option instead."
            )

        try:
            import uiautomation as auto
        except Exception as exc:
            raise BrowserNotAvailable(
                "The 'uiautomation' package is required to read your open tabs.\n\n"
                "Install it with:  pip install uiautomation"
            ) from exc

        self._log_progress("Reading the tabs you already have open...")

        titles = self._collect_tab_titles(auto)
        if not titles:
            raise BrowserNotAvailable(
                "No browser windows could be read.\n\n"
                "Make sure Brave (or Chrome/Edge) is open and not minimised to the tray, "
                "then try again."
            )

        self._log_progress(f"Found {len(titles)} open tabs across your browser windows.")

        found = []
        for title in titles:
            if not self._looks_like_profile_tab(title):
                continue
            cleaned = self._clean_tab_title(title)
            name, headline = self._split_title(cleaned)
            name = self._normalize_extracted_name(name)
            if not name:
                continue
            found.append({"fullName": name, "headline": headline})
            self._log_progress(f"  {name}" + (f" — {headline}" if headline else ""))

        self.contacts = self._dedupe_contacts(found)

        if not self.contacts:
            self._log_progress(
                "No LinkedIn profile tabs found. Open the profiles you want to contact "
                "in your browser, then scan again."
            )
            return []

        self._log_progress(f"Extracted {len(self.contacts)} profile names from your open tabs.")
        return self.contacts

    def _collect_tab_titles(self, auto):
        """Return every tab title across all Chromium-based browser windows.

        UI Automation is COM, and COM must be initialised per thread. Streamlit runs
        this from a script-runner thread, not the main one, so without this the very
        first call fails with "CoInitialize has not been called".
        """
        titles = []
        initialized = False
        try:
            try:
                auto.InitializeUIAutomationInCurrentThread()
                initialized = True
            except Exception as exc:
                # Already initialised on this thread is fine; anything else we retry raw.
                logger.debug(f"UI Automation thread init skipped: {exc}")

            root = auto.GetRootControl()
            windows = [
                window for window in root.GetChildren()
                if getattr(window, "ClassName", "") == "Chrome_WidgetWin_1" and (window.Name or "")
            ]

            for window in windows:
                tab_strip = self._find_tab_strip(window)
                if tab_strip is None:
                    # Chromium turns its accessibility tree on lazily, so the very first
                    # query can come back without a tab strip. The walk above is what
                    # triggers it; give it a moment and look once more.
                    time.sleep(1.5)
                    tab_strip = self._find_tab_strip(window)
                if tab_strip is None:
                    continue

                for tab in tab_strip.GetChildren():
                    if tab.ControlTypeName == "TabItemControl" and tab.Name:
                        titles.append(tab.Name)
        except Exception as exc:
            logger.error(f"UI Automation tab read failed: {exc}")
            self._log_progress(f"Could not read browser tabs: {exc}")
        finally:
            if initialized:
                try:
                    auto.UninitializeUIAutomationInCurrentThread()
                except Exception:
                    pass

        return titles

    @staticmethod
    def _find_tab_strip(window, max_depth=14):
        """Breadth-first search for the window's tab strip container."""
        frontier = [(window, 0)]
        while frontier:
            control, depth = frontier.pop(0)
            if depth > max_depth:
                continue
            try:
                children = control.GetChildren()
            except Exception:
                continue
            for child in children:
                try:
                    if child.ControlTypeName == "TabControl":
                        return child
                except Exception:
                    continue
                frontier.append((child, depth + 1))
        return None

    def extract_names(self):
        """Backwards-compatible alias for reading your open tabs."""
        try:
            return self.read_open_browser_tabs()
        except BrowserNotAvailable as exc:
            self._log_progress(str(exc))
            return []

    # ------------------------------------------------------------------
    # Screenshot / manual
    # ------------------------------------------------------------------

    def extract_from_tabs_screenshot(self, image_bytes):
        """
        Extract LinkedIn profile names from a screenshot of stacked browser tabs.
        Uses the configured Gemini model for image understanding, then normalizes the output.
        """
        if not Settings.GEMINI_API_KEY:
            self._log_progress("Gemini API key missing. Screenshot extraction requires AI to read the tab titles.")
            return []

        try:
            self._log_progress("Analyzing LinkedIn tab screenshot...")
            genai.configure(api_key=Settings.GEMINI_API_KEY)
            model = genai.GenerativeModel(Settings.GEMINI_MODEL)

            image = Image.open(image_bytes)
            prompt = """
            Read this screenshot of browser tabs showing LinkedIn profile pages.
            Extract only the person names visible in the tab titles.

            Rules:
            - Ignore the LinkedIn icon and the trailing text "| LinkedIn".
            - Ignore any leading unread count like "(3)".
            - Return one visible tab name per entry, in top-to-bottom order.
            - Do not invent or expand missing text that is not visible.
            - If a name is partially visible, return exactly the visible name.
            - Ignore non-profile tabs or navigation text.

            Output format:
            Return raw JSON only, as an array of strings.
            Example: ["Abhishek Yadav", "Anurag Paul"]
            """

            response = model.generate_content([prompt, image], request_options={"retry": None})
            response_text = getattr(response, "text", "").strip()
            names = self._parse_screenshot_model_response(response_text)

            if not names:
                self._log_progress("No names could be confidently read from the screenshot.")
                return []

            truncated = [name for name in names if name.endswith(("…", "..."))]
            if truncated:
                self._log_progress(
                    f"Warning: {len(truncated)} name(s) look truncated in the screenshot. "
                    "Check them before sending — a cut-off name produces a wrong email address."
                )

            self.contacts = self._dedupe_contacts([{"fullName": name, "headline": ""} for name in names])
            self._log_progress(f"Successfully extracted {len(self.contacts)} names from screenshot.")
            return self.contacts

        except Exception as e:
            logger.error(f"Screenshot extraction error: {e}")
            self._log_progress(f"Screenshot extraction failed: {str(e)}")
            return []

    def extract_from_clipboard(self, clipboard_text):
        """
        Extract names from manual input, one name per line.
        Runs the same normalization as the other paths so all three agree.
        """
        try:
            self._log_progress("Extracting names from manual input...")

            names = []
            for line in (clipboard_text or "").split('\n'):
                normalized = self._normalize_extracted_name(line)
                if normalized:
                    names.append({"fullName": normalized, "headline": ""})

            if not names:
                self._log_progress("No usable names provided.")
                return []

            self.contacts = self._dedupe_contacts(names)
            self._log_progress(f"Extracted {len(self.contacts)} names manually.")
            return self.contacts

        except Exception as e:
            self._log_progress(f"Manual parsing failed: {str(e)}")
            return []
