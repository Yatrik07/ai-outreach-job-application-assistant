# LinkedIn AI Job Assistant

A small automation tool I built to make the job outreach process less repetitive.

When applying to many companies, I noticed most of the work isn’t actually applying — it's researching recruiters, writing outreach messages, and keeping track of conversations. This project tries to streamline that workflow.

The app uses **Gemini AI**, **LinkedIn profile extraction**, and **automated email outreach** to help generate and send personalized messages at scale while still keeping the user in control of the process.

It runs as a **Streamlit web app** and can also be packaged and run inside a **Docker container**.

---

## What the app does

The tool combines a few pieces into one interface:

* Generate personalized outreach messages using **Google Gemini**
* Extract recruiter names from **LinkedIn profiles**
* Automatically generate company email formats
* Send cold emails or save them as Gmail drafts
* Track outreach campaigns
* Manage leads using a small **Kanban-style CRM board**

Instead of juggling multiple tools, everything happens in one place.

---

## Features

**AI Outreach Generation**

* Generates LinkedIn connection notes
* Creates personalized cold email subjects and bodies
* Can generate custom cover letters based on a job description

**Recruiter Extraction**

* Extract names from LinkedIn browser tabs
* Or paste recruiter names manually

**Email Automation**

* Generate company email addresses using patterns
* Send emails automatically via Gmail SMTP
* Option to save emails as drafts instead of sending

**Campaign Tracking**

* Logs every outreach campaign
* Tracks successful and failed email deliveries

**Mini CRM Board**

* Track leads through stages:

  * Drafted
  * Outreached
  * Replied
  * Interviewing
  * Rejected
  * Hired

---

## Screenshots

Add screenshots of the UI here.

Example:

```
/screenshots/app_overview.png
/screenshots/outreach_sender.png
```

![App Overview](screenshots/app_overview.png)

![Outreach Sender](screenshots/outreach_sender.png)

---

## Tech Stack

* **Python**
* **Streamlit**
* **Google Gemini API**
* **Playwright**
* **SQLite**
* **Docker**

---

## Running the project locally

Clone the repository:

```
git clone https://github.com/YOUR_USERNAME/ai-outreach-job-application-assistant.git
cd ai-outreach-job-application-assistant
```

Install dependencies:

```
pip install -r requirements.txt
```

Install Playwright browser:

```
playwright install chromium
```

Start the application:

```
streamlit run streamlit_app.py
```

The app will be available at:

```
http://localhost:8501
```

---

## Running with Docker

Build the Docker image:

```
docker build -t ai-outreach-job-application-assistant .
```

Create a `.env` file with your credentials:

```
GEMINI_API_KEY=your_key
SENDER_EMAIL=your_email
SENDER_PASSWORD=your_gmail_app_password
```

Run the container:

```
docker run -p 8501:8501 --env-file .env ai-outreach-job-assistant
```

Then open:

```
http://localhost:8501
```

---

## Notes

This project is meant as a **personal automation tool and learning project**.
Use responsibly when reaching out to recruiters or companies.

---

## Possible improvements

Some things I may add in the future:

* automated email reply detection
* better email pattern detection
* scheduling outreach campaigns
* improved LinkedIn scraping workflows
* optional backend worker queue for large campaigns

---

## License

MIT License
