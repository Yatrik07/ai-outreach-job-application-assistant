import streamlit as st
import pandas as pd
import time
import os
import sys

# Ensure the root directory is accessible for imports
project_root = os.path.dirname(os.path.abspath(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

import logging
from config.setting import Settings
from modules.browser_extractor import LinkedInExtractor
from modules.email_generator import EmailGenerator
from modules.email_sender import EmailSender
from modules.validators import Validators
from utils.logger import setup_logger
from utils.db_manager import DBManager
from modules.ai_assistant import AIAssistant

# Initialize Application State
st.set_page_config(page_title="AI Job Assistant", page_icon="🤖", layout="wide")
setup_logger()
logger = logging.getLogger(__name__)

# Ensure Data Dir Exists
os.makedirs(Settings.DATA_DIR, exist_ok=True)

# Init Database & AI
if 'db' not in st.session_state:
    st.session_state.db = DBManager()
if 'ai' not in st.session_state:
    st.session_state.ai = AIAssistant()

if 'contacts_df' not in st.session_state:
    st.session_state.contacts_df = None
if 'ai_drafts' not in st.session_state:
    st.session_state.ai_drafts = None
    
# State machine variables for step-by-step dispatch
if 'send_index' not in st.session_state:
    st.session_state.send_index = 0
if 'active_campaign_id' not in st.session_state:
    st.session_state.active_campaign_id = None
if 'target_company' not in st.session_state:
    st.session_state.target_company = "Unknown"


def render_sidebar():
    """Render Configuration Sidebar"""
    st.sidebar.header("⚙️ Configuration")
    
    with st.sidebar.expander("API Credentials", expanded=not (Settings.SENDER_EMAIL and Settings.GEMINI_API_KEY)):
        email = st.text_input("Gmail Address", value=Settings.SENDER_EMAIL)
        password = st.text_input("App Password", value=Settings.SENDER_PASSWORD, type="password")
        gemini_key = st.text_input("Gemini API Key", value=Settings.GEMINI_API_KEY, type="password")
        
        if st.button("Save Credentials"):
            if Validators.validate_email(email) or not email:
                Settings.save_credentials(email, password, gemini_key)
                # Re-init AI with new key
                st.session_state.ai = AIAssistant()
                st.success("Credentials saved securely!")
            else:
                st.error("Invalid email address format.")
    
    st.sidebar.markdown("---")
    
    st.sidebar.subheader("📄 Persistent Resume")
    has_resume = os.path.exists(Settings.RESUME_PATH)
    if has_resume:
        st.sidebar.success("✅ Resume is actively loaded.")
    else:
        st.sidebar.warning("⚠️ No Resume loaded.")
        
    resume_file = st.sidebar.file_uploader("Upload New Default Resume", type=["pdf"], help="This file will be saved permanently as your default application resume until you replace it.")
    if resume_file is not None:
        # Prevent infinite write/rerun loops by checking if we already processed this upload
        file_bytes = resume_file.getbuffer()
        file_hash = hash(file_bytes.tobytes())
        
        if st.session_state.get('last_uploaded_hash') != file_hash:
            with open(Settings.RESUME_PATH, "wb") as f:
                f.write(file_bytes)
            st.session_state['last_uploaded_hash'] = file_hash
            st.sidebar.success("Resume updated and saved permanently!")
            # Note: We do NOT call st.rerun() here to avoid recursive reload locks.
        
    st.sidebar.markdown("---")
    st.sidebar.subheader("Advanced Settings")
    st.session_state.delay = st.sidebar.number_input("Email Send Delay (seconds)", min_value=0.0, max_value=60.0, value=float(Settings.EMAIL_SEND_DELAY), step=0.5)


def run_extraction(extraction_mode, manual_names, email_template, body_template):
    """Execute Step 1 Data pipeline"""
    with st.spinner("Executing Data Extraction..."):
        try:
            extractor = LinkedInExtractor()
            
            if extraction_mode == "Open Browser Tabs":
                contacts = extractor.extract_names()
            else:
                contacts = extractor.extract_from_clipboard(manual_names)
                
            if not contacts:
                st.warning("No valid contacts were found.")
                return False
                
            generator = EmailGenerator()
            contacts = generator.parse_names(contacts)
            contacts = generator.generate_email_addresses(email_template)
            contacts = generator.personalize_email_bodies(body_template)
            
            df = pd.DataFrame(contacts)
            cols = ["firstName", "lastName", "email", "emailBody", "fullName"]
            available_cols = [c for c in cols if c in df.columns]
            st.session_state.contacts_df = df[available_cols]
            
            # Reset dispatch state on new extraction
            st.session_state.send_index = 0
            st.session_state.active_campaign_id = None
            
            return True
            
        except Exception as e:
            st.error(f"Extraction failed: {str(e)}")
            return False

def render_ai_tab():
    st.header("🤖 AI Application Assistant")
    st.markdown("Use Gemini Flash 1.5 to automatically write your connection notes and cold emails based on your background and the specific Job Description.")
    
    col1, col2 = st.columns([2, 1])
    
    with col1:
        company_name = st.text_input("Target Company Name")
        jd_text = st.text_area("Paste Job Description (JD)", height=300)
        
    with col2:
        # Load System Prompt
        default_prompt = "You are an expert career coach writing professional cold outreach. Keep emails concise and impactful."
        if os.path.exists(Settings.SYSTEM_PROMPT_PATH):
            with open(Settings.SYSTEM_PROMPT_PATH, "r", encoding="utf-8") as f:
                current_prompt = f.read()
        else:
            current_prompt = default_prompt
            
        system_prompt = st.text_area("AI System Prompt / Instructions", value=current_prompt, height=300)
        if st.button("💾 Save Prompt as Default"):
            with open(Settings.SYSTEM_PROMPT_PATH, "w", encoding="utf-8") as f:
                f.write(system_prompt)
            st.success("Prompt saved!")
            
        st.markdown("---")
        tone = st.select_slider(
            "🧠 AI Output Tone",
            options=["Strictly Formal", "Professional", "Conversational", "Aggressive / Startup"],
            value="Professional",
            help="Dynamically modifies the vocabulary and length of the generated emails."
        )
        
    st.markdown("---")
    action_col1, action_col2 = st.columns(2)
    
    with action_col1:
        if st.button("✨ Generate Outreach Elements (Note + Email)", type="primary"):
            logger.info("Button Clicked: Generate Outreach Elements")
            if not jd_text or not company_name:
                logger.warning("Missing JD or Company Name")
                st.warning("Please provide both a Company Name and Job Description.")
            elif not st.session_state.ai.is_configured():
                logger.warning("AI is not configured (missing API Key)")
                st.error("Please enter your Gemini API Key in the sidebar.")
            else:
                logger.info("Starting Gemini Generation Flow...")
                with st.spinner("Analyzing resume and JD... Generating outreach..."):
                    logger.info("Extracting text from PDF...")
                    resume_text = st.session_state.ai.extract_text_from_pdf(Settings.RESUME_PATH)
                    logger.info(f"Sending prompt to Gemini with {tone} tone...")
                    drafts = st.session_state.ai.generate_outreach_drafts(jd_text, company_name, resume_text, system_prompt, tone)
                    logger.info("Gemini responded.")
                    
                    if "error" in drafts:
                        logger.error(f"Gemini error: {drafts['error']}")
                        st.error(drafts["error"])
                    else:
                        st.session_state.ai_drafts = drafts
                        st.session_state.target_company = company_name
                        logger.info("Drafts saved to session state successfully.")
                        st.success("Drafts Generated successfully!")
                        
    with action_col2:
        if st.button("📄 Generate Custom Cover Letter"):
            if not jd_text or not company_name:
                st.warning("Please provide both a Company Name and Job Description.")
            elif not st.session_state.ai.is_configured():
                st.error("Please enter your Gemini API Key in the sidebar.")
            else:
                with st.spinner("Writing Cover Letter..."):
                    resume_text = st.session_state.ai.extract_text_from_pdf(Settings.RESUME_PATH)
                    letter = st.session_state.ai.generate_cover_letter(jd_text, company_name, resume_text, system_prompt, tone)
                    st.session_state.cover_letter_draft = letter

    # Display Results
    if st.session_state.ai_drafts:
        st.subheader("Generated Outreach Drafts")
        st.info("💡 You can push these directly to the **Outreach Sender** tab using the button below.")
        if st.button("➡️ Push Email Drafts to Outreach Sender", type="primary"):
            st.success("Drafts pushed successfully! Switch to the 📧 Outreach Sender tab to configure your targets.")
            
        st.text_area("LinkedIn Connection Note", value=st.session_state.ai_drafts.get("linkedin_note", ""), height=100)
        st.text_input("Cold Email Subject", value=st.session_state.ai_drafts.get("email_subject", ""))
        st.text_area("Cold Email Body", value=st.session_state.ai_drafts.get("email_body", ""), height=300)
        
    if getattr(st.session_state, 'cover_letter_draft', None):
        st.markdown("---")
        st.subheader("Generated Cover Letter")
        st.text_area("Cover Letter", value=st.session_state.cover_letter_draft, height=400)


def render_outreach_tab():
    st.header("Step 1: Configuration & Target Extraction")
    
    # Pre-fill data if AI pushed it
    default_company = st.session_state.target_company
    default_sub = f"Opportunity at {default_company} - {{firstname}}"
    default_body = "Dear {firstname},\n\nI hope you are doing well.\n\nBest regards,\nYatrikkumar Shah"
    
    if st.session_state.ai_drafts:
        default_sub = st.session_state.ai_drafts.get("email_subject", default_sub)
        default_body = st.session_state.ai_drafts.get("email_body", default_body)
    
    col1, col2 = st.columns(2)
    with col1:
        extraction_mode = st.radio("Extraction Method", ["Open Browser Tabs", "Manual Entry"])
        manual_names = ""
        if extraction_mode == "Manual Entry":
            manual_names = st.text_area("Paste names (one per line):", height=150)
            
    with col2:
        target_company = st.text_input("Target Company", value=default_company, help="Used to group your campaigns in the History tab.")
        domain = st.text_input("Company Domain", value="company.com", help="e.g. apple.com")
        
        format_options = [
            f"{{firstname}}.{{lastname}}@{domain}",
            f"{{firstname}}@{domain}",
            f"{{lastname}}@{domain}",
            f"{{firstname_initial}}.{{lastname}}@{domain}",
            f"{{firstname_initial}}{{lastname}}@{domain}",
            "Custom..."
        ]
        format_choice = st.selectbox("Email Format", format_options)
        
        if format_choice == "Custom...":
            email_template = st.text_input("Custom Format", value=f"{{firstname}}.{{lastname}}@{domain}")
        else:
            email_template = format_choice
            
        subject_template = st.text_input("Email Subject", value=default_sub)
        body_template = st.text_area("Email Body Template", value=default_body, height=150)
        
    if st.button("🚀 Extract & Generate Data", type="primary"):
        run_extraction(extraction_mode, manual_names, email_template, body_template)
        st.session_state.target_company = target_company
        
    st.markdown("---")
    st.header("Step 2: Review & Edit")
    
    if st.session_state.contacts_df is not None:
        st.info("💡 Review your contacts. Data edits here will reflect in the sent emails.")
        
        edited_df = st.data_editor(
            st.session_state.contacts_df,
            num_rows="dynamic",
            use_container_width=True,
            column_config={
                "emailBody": st.column_config.TextColumn("Personalized Email Body", width="large")
            }
        )
        final_contacts = edited_df.to_dict('records')
        total_contacts = len(final_contacts)
        
        st.markdown("---")
        st.header("Step 3: Dispatch Emails")
        
        attach_resume = st.checkbox("📎 Attach Persistent Resume to all emails", value=True)
        pdf_payload = Settings.RESUME_PATH if (attach_resume and os.path.exists(Settings.RESUME_PATH)) else None
        
        dispatch_mode = st.radio(
            "Dispatch Mode", 
            ["🚀 Immediate Send", "📥 Save to Gmail Drafts (For Manual Scheduling)"], 
            help="Choose whether to instantly send the emails or safely store them in your Gmail drafts folder to schedule their dispatch via the Gmail mobile app."
        )
        
        if not Settings.SENDER_EMAIL or not Settings.SENDER_PASSWORD:
            st.error("Please configure your Gmail credentials in the sidebar first!")
            return
            
        sender = EmailSender(Settings.SENDER_EMAIL, Settings.SENDER_PASSWORD)
        
        if total_contacts == 0:
            st.warning("No contacts to send to.")
            return

        # STATE 0: Not started
        if st.session_state.send_index == 0:
            st.warning(f"You have **{total_contacts}** emails queued.")
            
            button_label = "✉️ Send First Email (Verify Output)" if "Immediate" in dispatch_mode else "📥 Draft First Email (Verify Output)"
            
            if st.button(button_label, type="primary"):
                with st.spinner("Dispatching test email..." if "Immediate" in dispatch_mode else "Saving first email to Drafts..."):
                    camp_id = st.session_state.db.create_campaign(st.session_state.target_company, subject_template, total_contacts)
                    st.session_state.active_campaign_id = camp_id
                    
                    contact = final_contacts[0]
                    sub = subject_template.replace("{firstname}", contact.get("firstName", "")).replace("{lastname}", contact.get("lastName", ""))
                    
                    if "Immediate" in dispatch_mode:
                        success, err = sender.send_single_email(contact, sub, pdf_payload)
                        status_str = "Success"
                    else:
                        success, err = sender.save_to_drafts(contact, sub, pdf_payload)
                        status_str = "Drafted"
                    
                    if success:
                        st.session_state.db.log_email_sent(camp_id, contact.get("fullName", ""), contact.get("email", ""), status_str)
                        st.session_state.send_index = 1
                        st.rerun()
                    else:
                        st.session_state.db.log_email_sent(camp_id, contact.get("fullName", ""), contact.get("email", ""), "Failed", err)
                        st.error(f"Failed to process first email: {err}")
                        
        # STATE 1: Test sent, waiting for confirmation
        elif st.session_state.send_index == 1 and total_contacts > 1:
            first_success_msg = f"✅ The first email was sent to **{final_contacts[0].get('email')}**! Please check your outbox to ensure the formatting and attachments look correct." if "Immediate" in dispatch_mode else f"✅ The first email was successfully saved to your Gmail Drafts for **{final_contacts[0].get('email')}**! Please open your Gmail to verify."
            st.success(first_success_msg)
            
            col1, col2 = st.columns(2)
            with col1:
                cont_lbl = f"🚀 Continue Sending Remaining {total_contacts - 1} Emails" if "Immediate" in dispatch_mode else f"📥 Bulk Draft Remaining {total_contacts - 1} Emails"
                
                if st.button(cont_lbl, type="primary"):
                    with st.status("Dispatching Remaining Emails..." if "Immediate" in dispatch_mode else "Saving Remaining Emails to Drafts...", expanded=True) as status:
                        camp_id = st.session_state.active_campaign_id
                        
                        for idx in range(1, total_contacts):
                            contact = final_contacts[idx]
                            sub = subject_template.replace("{firstname}", contact.get("firstName", "")).replace("{lastname}", contact.get("lastName", ""))
                            
                            st.write(f"Processing {contact.get('email')}...")
                            if "Immediate" in dispatch_mode:
                                success, err = sender.send_single_email(contact, sub, pdf_payload)
                                status_str = "Success"
                            else:
                                success, err = sender.save_to_drafts(contact, sub, pdf_payload)
                                status_str = "Drafted"
                            
                            if success:
                                st.session_state.db.log_email_sent(camp_id, contact.get("fullName", ""), contact.get("email", ""), status_str)
                            else:
                                st.session_state.db.log_email_sent(camp_id, contact.get("fullName", ""), contact.get("email", ""), "Failed", err)
                                
                            time.sleep(st.session_state.delay)
                            
                        st.session_state.send_index = total_contacts
                        status.update(label="All remaining emails dispatched!" if "Immediate" in dispatch_mode else "All remaining emails Drafted!", state="complete", expanded=False)
                        st.balloons()
            
            with col2:
                if st.button("🛑 Abort Campaign"):
                    st.session_state.send_index = 0
                    st.warning("Campaign aborted. No further emails sent.")
                    
        # STATE 2: Completed
        elif st.session_state.send_index >= total_contacts:
            st.success("🎉 Campaign fully dispatched! Check the Campaign History tab to view the logs.")
            if st.button("Reset Workflow"):
                st.session_state.send_index = 0
                st.session_state.active_campaign_id = None
                st.session_state.ai_drafts = None
                st.rerun()

    else:
        st.info("Complete Step 1 to generate the preview table.")

def render_history_tab():
    st.header("📊 Campaign History")
    
    history_data = st.session_state.db.get_campaign_history()
    
    if not history_data:
        st.info("No outbound campaigns have been logged yet.")
        return
        
    df = pd.DataFrame(history_data)
    
    st.markdown("### 🏢 Overview by Company")
    company_grouped = df.groupby('Target Company').agg({
        'Total Target': 'sum',
        'Successful': 'sum',
        'Failed': 'sum'
    }).reset_index()
    st.dataframe(company_grouped, use_container_width=True)
    
    st.markdown("### 📋 All Campaigns")
    st.dataframe(df, use_container_width=True)
    
    csv = df.to_csv(index=False).encode('utf-8')
    st.download_button(
        label="📥 Download History CSV",
        data=csv,
        file_name='outreach_history.csv',
        mime='text/csv',
    )
    
    st.markdown("---")
    st.markdown("### 🔍 Drill Down")
    selected_campaign = st.selectbox("Select a Campaign ID to view individual recipients:", options=df["Campaign ID"].tolist())
    
    if selected_campaign:
        emails = st.session_state.db.get_emails_for_campaign(selected_campaign)
        st.dataframe(pd.DataFrame(emails), use_container_width=True)

def update_lead_status(lead_id, widget_key):
    """Callback to update lead status and instantly write to DB"""
    new_status = st.session_state[widget_key]
    st.session_state.db.update_lead_status(lead_id, new_status)

def render_crm_tab():
    st.header("💼 CRM Kanban Board")
    st.markdown("Track your application pipelines! Change a status below to move the card.")
    
    leads = st.session_state.db.get_all_leads()
    if not leads:
        st.info("No active leads found. Generate and send some emails first!")
        return
        
    statuses = ['Drafted', 'Outreached', 'Replied', 'Interviewing', 'Rejected', 'Hired']
    
    # Create dynamic columns for the board
    cols = st.columns(len(statuses))
    
    for i, status in enumerate(statuses):
        with cols[i]:
            st.markdown(f"### {status}")
            st.markdown("---")
            
            status_leads = [L for L in leads if L['Status'] == status]
            
            for lead in status_leads:
                # Colorful card styling
                with st.container(border=True):
                    st.markdown(f"**🏢 {lead['Company']}**")
                    st.caption(f"👤 {lead['Name']}")
                    st.caption(f"📅 {lead['Date'].split(' ')[0]}")
                    
                    # Ensure status falls back if something weird happened
                    current_idx = statuses.index(status) if status in statuses else 0
                    widget_key = f"status_box_{lead['ID']}"
                    
                    st.selectbox(
                        "Move to:", 
                        statuses, 
                        index=current_idx, 
                        key=widget_key,
                        label_visibility="collapsed",
                        on_change=update_lead_status,
                        args=(lead['ID'], widget_key)
                    )


def main():
    st.title("🤖 LinkedIn AI Job Assistant")
    st.markdown("Draft hyper-personalized cover letters and cold emails using Gemini 1.5, and automate your dispatch pipeline.")
    
    render_sidebar()
    
    tab1, tab2, tab3, tab4 = st.tabs(["🤖 AI Generation", "📧 Outreach Sender", "📊 Campaign History", "💼 CRM Board"])
    
    with tab1:
        render_ai_tab()
        
    with tab2:
        render_outreach_tab()
        
    with tab3:
        render_history_tab()
        
    with tab4:
        render_crm_tab()

if __name__ == "__main__":
    main()
