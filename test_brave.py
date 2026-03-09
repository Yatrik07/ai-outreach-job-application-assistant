from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
import traceback

print("Testing Brave Browser Connection...")

try:
    options = Options()
    # Explicitly set brave path
    options.binary_location = r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"
    
    # Try adding debugging port to attach to existing instance if running
    options.add_experimental_option("debuggerAddress", "127.0.0.1:9222")
    
    # Or start fresh
    # driver = webdriver.Chrome(options=options)
    
    print("Initializing...")
    driver = webdriver.Chrome(options=options)
    
    print("Successfully connected!")
    print(f"Tabs open: {len(driver.window_handles)}")
    
    driver.quit()
    
except Exception as e:
    print(f"\nCRASH DETECTED:\n")
    print(traceback.format_exc())
