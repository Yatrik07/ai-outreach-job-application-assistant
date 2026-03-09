import os
import PyPDF2
import google.generativeai as genai
import json
import logging
from config.setting import Settings

logger = logging.getLogger(__name__)

class AIAssistant:
    """Handles all interaction with the Gemini API and document parsing."""
    
    def __init__(self):
        self.api_key = Settings.GEMINI_API_KEY
        if self.api_key:
            genai.configure(api_key=self.api_key)
            # Use Gemini 1.5 Flash as requested (fast, free tier available)
            self.model = genai.GenerativeModel('gemini-3-flash-preview')
        else:
            self.model = None
            
    def is_configured(self):
        return self.model is not None
            
    def extract_text_from_pdf(self, pdf_path):
        """Extract all text from a locally stored PDF file."""
        if not os.path.exists(pdf_path):
            return "No Resume file attached."
            
        try:
            text = ""
            with open(pdf_path, 'rb') as file:
                reader = PyPDF2.PdfReader(file)
                for page_num in range(len(reader.pages)):
                    page = reader.pages[page_num]
                    text += page.extract_text() + "\n"
            return text
        except Exception as e:
            logger.error(f"Failed to read PDF {pdf_path}: {e}")
            return f"Error reading resume: {str(e)}"

    def generate_outreach_drafts(self, jd_text, company_name, resume_text, system_prompt, tone="Professional"):
        """
        Asks Gemini to generate a LinkedIn Note, Cold Email Subject, and Cold Email Body.
        Returns a dictionary by instructing the model to output strict JSON.
        """
        if not self.is_configured():
            return {"error": "Gemini API Key is missing. Please configure it in the sidebar."}
            
        prompt = f"""
        {system_prompt}
        
        TONE ENFORCEMENT: Write directly in a '{tone}' tone. Adjust your vocabulary and sentence length accordingly.
        
        --- INPUT DATA ---
        TARGET COMPANY: {company_name}
        
        JOB DESCRIPTION:
        {jd_text}
        
        MY RESUME:
        {resume_text}
        ------------------
        
        TASK:
        Based strictly on the instructions in the system prompt and the provided input data above, you must generate three things:
        1. A personalized LinkedIn connection note (max 300 characters).
        2. A Cold Email Subject Line.
        3. A Cold Email Body.
        
        OUTPUT FORMAT:
        You must return your response as a RAW, VALID JSON object with exactly these three keys:
        "linkedin_note"
        "email_subject"
        "email_body"
        
        Do not include markdown blocks like ```json. Return ONLY the raw JSON string.
        """
        try:
            response = self.model.generate_content(prompt)
            output_text = response.text.replace("```json", "").replace("```", "").strip()
            
            try:
                # Parse the JSON response
                drafts = json.loads(output_text)
                return {
                    "linkedin_note": drafts.get("linkedin_note", ""),
                    "email_subject": drafts.get("email_subject", ""),
                    "email_body": drafts.get("email_body", "")
                }
            except json.JSONDecodeError:
                logger.error(f"Gemini did not return valid JSON. Raw Output: {output_text}")
                return {"error": "The AI model failed to format the response properly. Please try again or adjust your system prompt to emphasize strict JSON."}
                
        except Exception as e:
            logger.error(f"Gemini API Error: {e}")
            return {"error": f"API Error: {str(e)}"}

    def generate_cover_letter(self, jd_text, company_name, resume_text, system_prompt, tone="Professional"):
        """
        Generates a custom Cover Letter on demand.
        Returns pure string text.
        """
        if not self.is_configured():
            return "Gemini API Key is missing. Please configure it in the sidebar."
            
        prompt = f"""
        {system_prompt}
        
        TONE ENFORCEMENT: Write directly in a '{tone}' tone. Adjust your vocabulary and sentence length accordingly.
        
        --- INPUT DATA ---
        TARGET COMPANY: {company_name}
        
        JOB DESCRIPTION:
        {jd_text}
        
        MY RESUME:
        {resume_text}
        ------------------
        
        TASK:
        Write a highly professional, engaging, and customized Cover Letter for this specific role at {company_name}. 
        Use my resume to highlight my most relevant experiences that match their job description.
        Do not output JSON for this task. Output the final cover letter as properly formatted text.
        """
        
        try:
            response = self.model.generate_content(prompt)
            return response.text.strip()
        except Exception as e:
            logger.error(f"Gemini API Cover Letter Error: {e}")
            return f"API Error: {str(e)}"
