"""
LinkedIn profile name extraction from browser tabs using Playwright
"""
import time
import logging
import os
from playwright.sync_api import sync_playwright

logger = logging.getLogger(__name__)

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
    
    def extract_names(self):
        """
        Extract names from all open tabs using Playwright Persistent Context
        Returns: List of contacts with fullName
        """
        try:
            self._log_progress("🔍 Starting LinkedIn name extraction via Playwright...")
            self._log_progress("🌐 Initializing dedicated Browser Window...")
            
            # Create a path for the persistent browser profile
            project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            user_data_dir = os.path.join(project_root, "brave_data_profile")
            os.makedirs(user_data_dir, exist_ok=True)
            
            with sync_playwright() as p:
                # Launch persistent context
                self._log_progress("⚠️ A new browser window will open. Leave it open!")
                self._log_progress("-> Log into LinkedIn if needed, open your target profile tabs, and KEEP THIS WINDOW OPEN.")
                self._log_progress("-> Note: This script will extract names from ALL currently open tabs in that window.")
                self._log_progress("Waiting 15 seconds for you to open the tabs...")
                
                # We use chromium (Brave's engine) natively
                context = p.chromium.launch_persistent_context(
                    user_data_dir=user_data_dir,
                    headless=False,
                    args=["--start-maximized"]
                )
                
                # Give user time to operate the window manually
                time.sleep(15) 
                
                # Get all pages (tabs) currently open in that specific context
                pages = context.pages
                self._log_progress(f"📑 Found {len(pages)} open tabs.")
                
                if len(pages) <= 1 and pages[0].url == "about:blank":
                     self._log_progress("❌ No tabs were opened. You must navigate to LinkedIn profiles.")
                     context.close()
                     return []

                # Iterate through all tabs
                for idx, page in enumerate(pages, 1):
                    try:
                        # Bring tab to front
                        page.bring_to_front()
                        
                        # Wait for the main h1 to load (LinkedIn puts the person's name here)
                        # Timeout set to 3 seconds so we don't hang forever on non-linkedin tabs
                        try:
                            page.wait_for_selector("h1", timeout=3000)
                            name_element = page.locator("h1").first
                            full_name = name_element.inner_text().strip()
                        except:
                            self._log_progress(f"⊘ Tab {idx}: Could not find an H1 tag. Skipping.")
                            continue
                        
                        # Validate name
                        if full_name and len(full_name) > 2 and "linkedin" not in full_name.lower():
                            self.contacts.append({"fullName": full_name})
                            self._log_progress(f"✓ Tab {idx}: {full_name}")
                        else:
                            self._log_progress(f"⊘ Tab {idx}: Extracted text '{full_name}' was invalid.")
                            
                    except Exception as e:
                        self._log_progress(f"✗ Tab {idx}: Error parsing - {str(e)}")
                        continue
                
                context.close()
            
            if not self.contacts:
                self._log_progress("❌ No valid profiles found in any tab.")
                return []
            
            self._log_progress(f"✅ Successfully extracted {len(self.contacts)} names!")
            return self.contacts
            
        except Exception as e:
            self._log_progress(f"❌ Browser extraction failed: {str(e)}")
            logger.error(f"Extraction error: {e}")
            return []
    
    def extract_from_clipboard(self, clipboard_text):
        """
        Extract names from clipboard (manual input)
        Format: One name per line
        """
        try:
            self._log_progress("📋 Extracting names from manual input...")
            
            names = [name.strip() for name in clipboard_text.split('\n') if name.strip()]
            
            if not names:
                self._log_progress("❌ No names provided.")
                return []
            
            self.contacts = [{"fullName": name} for name in names]
            self._log_progress(f"✅ Extracted {len(names)} names manually")
            
            return self.contacts
            
        except Exception as e:
            self._log_progress(f"❌ Manual parsing failed: {str(e)}")
            return []
