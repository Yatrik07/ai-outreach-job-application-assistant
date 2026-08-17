# LinkedIn AI Job Assistant

A Streamlit-based outreach assistant for generating LinkedIn connection notes, cold emails, cover letters, and recruiter-contact workflows.

It combines:

- Gemini-powered outreach generation, written separately for each kind of recipient
  (recruiter, technical hiring manager, future peer, founder)
- Resume-aware drafting from a library of resume variants
- Contact discovery from your open browser tabs, a pasted screenshot, or manual entry
- Address-pattern learning and SMTP verification before anything is sent
- Gmail send / Gmail draft creation over a single reused session
- Persistent SQLite history, a lead pipeline, and a library of saved AI runs

---

## First run

1. `python -m venv venv && venv\Scripts\activate && pip install -r requirements.txt`
2. Start the app with `run_assistant.bat` (or `streamlit run streamlit_app.py`).
3. Go to **Settings → Your profile** and fill in your name, contact details, and links.
   This is what fills your email signature and grounds every AI prompt — nothing about
   your identity is hardcoded in the source.
4. Go to **Settings → Credentials** and add your Gemini API key and a Gmail
   [App Password](https://support.google.com/accounts/answer/185833) (not your normal password).
5. Go to **Settings → Resumes** and upload at least one resume PDF.

---

## Pages

| Page | What it is for |
| --- | --- |
| **Generate** | Paste a JD, pick recipient types, get a distinct note/subject/body for each. Also cover letters and one-off custom tasks. |
| **Outreach** | Find contacts, work out their addresses, verify them, then send or draft. |
| **Follow-ups** | Contacts who haven't replied yet, with a generated nudge that threads under the original. |
| **Library** | Every saved generation, reloadable without spending another API call. |
| **Pipeline** | Everyone you have contacted and what stage they are at. |
| **History** | Campaign logs, delivery and failure rates, CSV export. |
| **Settings** | Profile, credentials, resume variants. |

**✨ New application** in the sidebar clears the current company, JD, drafts and contacts
so you can start the next one. It saves any edits you made to the drafts back to their
saved run first, so nothing is lost — everything stays in the Library. Your credentials,
profile, resumes, tone and system prompt are preferences and are never cleared.

---

## Application Architecture

### Entry points

- `streamlit_app.py`
  Main web application entry point. This is the container entry point.
- `main.py`
  Legacy desktop / PyQt launcher. Not used by the Streamlit app or the Docker image,
  and its PyQt6 dependency is deliberately not in `requirements.txt`.

### Core modules

- `modules/ai_assistant.py`
  Gemini integration, per-persona prompt construction, retries, PDF text extraction
- `modules/browser_extractor.py`
  Contact extraction from your open browser tabs, a screenshot, or manual input
- `modules/email_generator.py`
  Name parsing and email personalization
- `modules/email_verifier.py`
  MX lookup, SMTP recipient probing, and per-domain address-pattern discovery
- `modules/email_sender.py`
  Gmail SMTP send + IMAP draft saving over one reused authenticated session
- `utils/db_manager.py`
  SQLite persistence for campaign history, lead pipeline, and saved AI runs
- `utils/logger.py`
  Console + rotating file logging
- `config/setting.py`
  Runtime configuration, environment loading, data paths
- `config/profile.py`
  Your identity: signature rendering and the profile block injected into every prompt

### Runtime state

The app writes user-specific state at runtime:

- SQLite database
- uploaded resumes
- saved prompts
- saved AI generations
- logs
- optional saved credentials

Those files are intentionally kept outside the container image by using a mounted runtime directory.

---

## Dependencies

Python dependencies are declared in `requirements.txt`, pinned so rebuilds stay reproducible:

- `streamlit`, `pandas` — UI and tables
- `uiautomation` — reading the titles of your open browser tabs (Windows only)
- `python-dotenv` — credential loading
- `google-generativeai` — Gemini
- `PyPDF2`, `Pillow` — resume and screenshot parsing
- `streamlit-paste-button` — paste a screenshot straight from the clipboard
- `dnspython` — MX lookups for address verification

System dependencies are installed in the Docker image for:

- Streamlit web runtime
- Playwright Chromium runtime
- healthcheck support via `curl`

---

## Sensitive Data Handling

The Docker image does **not** include:

- Gemini API keys
- Gmail app passwords
- sender email credentials
- resumes
- SQLite database files
- user prompts, logs, or saved outreach history

All of that is expected at runtime via:

- environment variables
- a mounted `.env` file
- files uploaded through the UI
- a mounted runtime directory

---

## Docker Assets

### Dockerfile

The provided `Dockerfile`:

- uses `python:3.11-slim`
- installs only the required OS packages
- installs Python dependencies
- installs Playwright Chromium
- copies only the application code needed at runtime
- defines a runtime volume at `/app/runtime`
- runs the app as a non-root user

### .dockerignore

The provided `.dockerignore` excludes:

- local virtual environments
- `.env` files
- databases
- uploaded resumes and runtime data
- logs
- Git metadata
- temporary folders
- screenshots and local helper files not needed in the runtime image

---

## Runtime Configuration Strategy

The container is designed around a mounted runtime directory:

- runtime mount path inside container: `/app/runtime`
- app data path inside container: `/app/runtime/data`
- app env file inside container: `/app/runtime/.env`

That means:

- resumes persist across container restarts
- SQLite history persists across container restarts
- saved AI runs persist across container restarts
- optional saved credentials entered through the UI can persist too, if `/app/runtime` is mounted

### Option 1: Environment variables only

Pass credentials directly when starting the container:

```bash
docker run -d \
  --name linkedin-ai-job-assistant \
  -p 8501:8501 \
  -v linkedin_ai_runtime:/app/runtime \
  -e GEMINI_API_KEY=your_gemini_key \
  -e SENDER_EMAIL=your_email@gmail.com \
  -e SENDER_PASSWORD=your_gmail_app_password \
  your-dockerhub-username/linkedin-ai-job-assistant:latest
```

### Option 2: Mounted `.env` file

Create a local `.env` file from `.env.example`:

```env
GEMINI_API_KEY=your_gemini_key
SENDER_EMAIL=your_email@gmail.com
SENDER_PASSWORD=your_gmail_app_password
```

Then run:

```bash
docker run -d \
  --name linkedin-ai-job-assistant \
  -p 8501:8501 \
  -v linkedin_ai_runtime:/app/runtime \
  --env-file .env \
  your-dockerhub-username/linkedin-ai-job-assistant:latest
```

### Option 3: Interactive setup in the UI

The user can start the container without credentials and fill them in on the **Settings** page:

```bash
docker run -d \
  --name linkedin-ai-job-assistant \
  -p 8501:8501 \
  -v linkedin_ai_runtime:/app/runtime \
  your-dockerhub-username/linkedin-ai-job-assistant:latest
```

If `/app/runtime` is mounted, credentials saved from the UI can persist in `/app/runtime/.env`.

---

## What the End User Must Provide

At runtime, the end user should provide:

- their own profile (name, contact details, links) on the Settings page — this is what
  signs their emails, so it must be filled in before sending
- Gemini API key
- Gmail address
- Gmail app password
- one or more resume PDFs
- job descriptions to analyze

Optional:

- a mounted `.env` file
- a mounted runtime directory or named Docker volume for persistence

---

## Build the Docker Image Locally

From the repository root:

```bash
docker build -t linkedin-ai-job-assistant:latest .
```

To use your Docker Hub namespace:

```bash
docker build -t your-dockerhub-username/linkedin-ai-job-assistant:latest .
```

---

## Tag and Push to Docker Hub

Log in first:

```bash
docker login
```

Build:

```bash
docker build -t your-dockerhub-username/linkedin-ai-job-assistant:latest .
```

Optional version tag:

```bash
docker tag your-dockerhub-username/linkedin-ai-job-assistant:latest your-dockerhub-username/linkedin-ai-job-assistant:1.0.0
```

Push:

```bash
docker push your-dockerhub-username/linkedin-ai-job-assistant:latest
docker push your-dockerhub-username/linkedin-ai-job-assistant:1.0.0
```

---

## End-User Install Instructions

Once the image is published, your friend can pull it with:

```bash
docker pull your-dockerhub-username/linkedin-ai-job-assistant:latest
```

Then run it:

```bash
docker run -d \
  --name linkedin-ai-job-assistant \
  -p 8501:8501 \
  -v linkedin_ai_runtime:/app/runtime \
  your-dockerhub-username/linkedin-ai-job-assistant:latest
```

Open:

```text
http://localhost:8501
```

If they want credentials loaded automatically:

```bash
docker run -d \
  --name linkedin-ai-job-assistant \
  -p 8501:8501 \
  -v linkedin_ai_runtime:/app/runtime \
  --env-file .env \
  your-dockerhub-username/linkedin-ai-job-assistant:latest
```

---

## Useful Docker Commands

See logs:

```bash
docker logs -f linkedin-ai-job-assistant
```

Stop:

```bash
docker stop linkedin-ai-job-assistant
```

Remove container:

```bash
docker rm -f linkedin-ai-job-assistant
```

Remove runtime volume too:

```bash
docker volume rm linkedin_ai_runtime
```

---

## Finding contacts

Three modes, on the **Outreach** page.

### My open browser tabs (recommended)

Open the LinkedIn profiles you want in your **normal Brave** — the one you already use,
already signed in — then click **Scan for contacts**. That is the whole workflow. No
setup, no separate window, no flags.

It reads the titles of the tabs you already have open and keeps the ones that look like
a person's profile, skipping `Feed`, company pages such as `Acme: People`, and search
results. Anything ambiguous is kept and shown in the review grid rather than dropped.

#### How it works, and why not DevTools

This uses **Windows UI Automation** — the same accessibility interface a screen reader
or the taskbar uses to read window titles. It can see tab titles and nothing else: not
page content, not cookies, not your session.

The obvious alternative, the Chrome DevTools Protocol, does not work for this. Since
version 136 Chromium-based browsers [deliberately ignore `--remote-debugging-port` on the
default profile](https://developer.chrome.com/blog/remote-debugging-port), because
debugging access to your real profile would expose your saved passwords and cookies. That
leaves CDP able to reach only a throwaway profile that is not signed into LinkedIn —
useless here. UI Automation reads the real browser without needing that access at all.

#### Requirements

Windows, plus the `uiautomation` package (in `requirements.txt`). Works with Brave,
Chrome and Edge, across every open window. Not available on macOS/Linux or in Docker —
use the screenshot option there.

Only titles are available for background tabs, so a contact's headline is filled in only
when the tab title carries one.

### Screenshot of LinkedIn tabs

Take a screenshot (`Win+Shift+S`) and paste it directly into the app — no need to save
a file first. Gemini reads the names out of the tab titles. Names that appear truncated
in the screenshot are flagged, because a cut-off name produces a wrong address.

### Manual entry

One name per line.

---

## Follow-ups

Most replies come from the second touch, not the first. Two days after a send (adjustable),
those contacts appear on the **Follow-ups** page, and after 8am the app surfaces the queue
itself the first time you open it that day.

**Replies are checked before anything is sent.** *Check for replies* scans your inbox over
IMAP, matches senders against the people you contacted, and moves them to *Replied* so they
drop out of the queue — nudging someone who already answered is worse than not following up
at all. The same scan catches bounces from `mailer-daemon` and retires those addresses.

Only headers are read for ordinary mail: the scan sees who wrote to you and when, never what
they said. Full message bodies are fetched only for bounce notifications, where the failed
recipient is buried in the text.

The nudge itself is written once per company and recipient type, not once per person, and is
grounded in your resume — it is explicitly forbidden from inventing projects, tools or
metrics that aren't in it. It sends as a reply threaded under the original message, so it
appears as a bump of that conversation rather than a fresh email.

Defaults: wait 2 days, at most 2 nudges per contact, 3 days between them, and never resurrect
a thread older than 14 days.

---

## Address verification

Guessing `{firstname}.{lastname}@company.com` always bounces at some rate, and bounces
damage the sender reputation your real mail depends on. Two tools on the Outreach page:

- **Learn this company's pattern** — probes the domain's mail server with each common
  pattern using your first contact, then applies whichever one is accepted to everyone
  and remembers it for future campaigns at the same company.
- **Verify addresses** — asks each mail server whether it would accept the recipient,
  without sending anything. Results show as ✅ valid, ❌ invalid, ⚠️ catch-all
  (the domain accepts everything, so nothing can be confirmed), or ❔ unknown.

Sending is blocked behind an explicit confirmation if any address failed verification,
and a daily send guard stops you before you hit Gmail's account limits.

**A caveat about your network.** Mailbox-level probing needs outbound port 25, which most
home ISPs block. When that is the case the app says so and both features fall back to what
still works from there: syntax validation and an MX lookup, which reliably catches typo'd
and dead domains. Full mailbox verification works from a VPS or any connection with port 25
open.

---

## Notes About Browser Extraction in Docker

Reading open tabs uses Windows UI Automation against a browser on your desktop, so inside
Docker use:

- `Screenshot of LinkedIn tabs`
- `Manual entry`

Those are the recommended extraction modes for friends using the Docker image.

---

## License

MIT License
