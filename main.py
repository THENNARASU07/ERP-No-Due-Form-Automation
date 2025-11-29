import argparse
import base64
import getpass
import logging
import os
import shutil
import smtplib
import sys
import time
from datetime import datetime
from email.message import EmailMessage

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

try:
    import chromedriver_autoinstaller
except Exception:
    chromedriver_autoinstaller = None

LOG_FILE = "erp_nodues.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_FILE), logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


def get_download_dir(preferred: str | None = None, clean: bool = True):
    if preferred:
        expanded = os.path.expandvars(os.path.expanduser(preferred))
        base = os.path.abspath(expanded)
    else:
        base = os.path.join(os.getcwd(), "downloads")
    os.makedirs(base, exist_ok=True)
    if clean:
        for entry in os.listdir(base):
            full_path = os.path.join(base, entry)
            try:
                if os.path.isfile(full_path):
                    os.remove(full_path)
            except Exception:
                logger.debug("Could not remove stale download file: %s", full_path)
    return base


def wait_for_file_download(download_dir, timeout=30):
    """Wait for a PDF file to be downloaded"""
    logger.info("Waiting for PDF file to download...")
    end_time = time.time() + timeout
    while time.time() < end_time:
        files = [f for f in os.listdir(download_dir) if f.endswith('.pdf')]
        if files:
            pdf_file = os.path.join(download_dir, files[0])
            # Wait a bit more to ensure file is fully written
            time.sleep(2)
            if os.path.getsize(pdf_file) > 1000:  # File should be > 1KB
                logger.info("PDF file downloaded: %s", pdf_file)
                return pdf_file
        time.sleep(0.5)
    return None


def save_pdf_from_active_page(driver, out_file_path: str):
    """Generate PDF from current page using Chrome DevTools"""
    try:
        driver.execute_cdp_cmd("Page.enable", {})
        params = {"printBackground": True}
        result = driver.execute_cdp_cmd("Page.printToPDF", params)
        pdf_b64 = result.get("data")
        if not pdf_b64:
            logger.error("No PDF data returned from Chrome CDP printToPDF")
            return False
        pdf_bytes = base64.b64decode(pdf_b64)
        with open(out_file_path, "wb") as file_handle:
            file_handle.write(pdf_bytes)
        logger.info("✓ PDF saved via Chrome DevTools to %s", out_file_path)
        return True
    except Exception as exc:
        logger.exception("Failed to save PDF via Page.printToPDF: %s", exc)
        return False


def rename_and_move_file(src_path: str, dest_dir: str, prefix: str = "NoDueReport") -> str:
    dt = datetime.now().strftime("%d-%m-%Y")
    dest_name = f"{prefix}_{dt}.pdf"
    dst_path = os.path.join(dest_dir, dest_name)
    shutil.move(src_path, dst_path)
    logger.info("✓ Renamed to: %s", dst_path)
    return dst_path


def send_via_smtp_gmail(from_addr, password, to_addr, subject, body, file_path):
    logger.info("Sending email to %s", to_addr)
    
    msg = EmailMessage()
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body)

    with open(file_path, "rb") as file_handle:
        data = file_handle.read()
        msg.add_attachment(data, maintype="application", subtype="pdf", filename=os.path.basename(file_path))

    try:
        clean_password = password.replace(" ", "")
        
        logger.info("Connecting to Gmail SMTP...")
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=10) as server:
            server.ehlo()
            server.starttls()
            server.login(from_addr, clean_password)
            server.send_message(msg)
            logger.info("✓ Email sent successfully to %s", to_addr)
        return True
    except smtplib.SMTPAuthenticationError as auth_err:
        logger.error("Gmail Authentication Failed: %s", auth_err)
        return False
    except Exception as exc:
        logger.exception("Failed to send email: %s", exc)
        return False


def click_element_fast(driver, xpath, description):
    """Fast click with minimal retries"""
    try:
        wait = WebDriverWait(driver, 15)
        element = wait.until(EC.element_to_be_clickable((By.XPATH, xpath)))
        driver.execute_script("arguments[0].scrollIntoView(true);", element)
        time.sleep(0.3)
        element.click()
        logger.info("✓ Clicked: %s", description)
        return True
    except Exception as e1:
        try:
            element = driver.find_element(By.XPATH, xpath)
            driver.execute_script("arguments[0].click();", element)
            logger.info("✓ Clicked (JS): %s", description)
            return True
        except Exception as e2:
            logger.error("✗ Could not click %s", description)
            return False


def automate_erp_stjosephs(erp_url: str, user: str, pwd: str, email_from: str, 
                            email_password: str, email_to: str, download_dir: str | None = None) -> str | None:
    download_dir = download_dir or get_download_dir()

    chromedriver_path = None
    if chromedriver_autoinstaller:
        try:
            chromedriver_path = chromedriver_autoinstaller.install()
            logger.info("Chromedriver ready")
        except Exception:
            pass

    options = Options()
    prefs = {
        "download.default_directory": os.path.abspath(download_dir),
        "download.prompt_for_download": False,
        "download.directory_upgrade": True,
    }
    options.add_experimental_option("prefs", prefs)

    service = Service(executable_path=chromedriver_path) if chromedriver_path else Service()
    driver = webdriver.Chrome(service=service, options=options)

    try:
        logger.info("="*60)
        logger.info("STEP 1: OPENING ERP PORTAL")
        logger.info("="*60)
        driver.get(erp_url)
        time.sleep(3)

        logger.info("="*60)
        logger.info("STEP 2: LOGIN")
        logger.info("="*60)
        
        username_el = None
        for xp in ["//input[@id='ctl00_LoginUserControl1_txtUserName']", "//input[contains(@id, 'txtUserName')]", "//input[@type='text']"]:
            try:
                if driver.find_elements(By.XPATH, xp):
                    username_el = driver.find_element(By.XPATH, xp)
                    break
            except:
                pass

        password_el = None
        for xp in ["//input[@id='ctl00_LoginUserControl1_txtPassword']", "//input[contains(@id, 'txtPassword')]", "//input[@type='password']"]:
            try:
                if driver.find_elements(By.XPATH, xp):
                    password_el = driver.find_element(By.XPATH, xp)
                    break
            except:
                pass

        if username_el and password_el:
            username_el.click()
            username_el.clear()
            username_el.send_keys(user)
            logger.info("✓ Username entered")

            password_el.click()
            password_el.clear()
            password_el.send_keys(pwd)
            logger.info("✓ Password entered")

            # Check for captcha
            try:
                captcha_elements = driver.find_elements(By.XPATH, "//input[contains(@id, 'captcha') or contains(@placeholder, 'Captcha')]")
                if captcha_elements and captcha_elements[0].is_displayed():
                    print("\n⚠ CAPTCHA REQUIRED - Look at browser window")
                    captcha_value = input("Enter captcha: ").strip()
                    if captcha_value:
                        captcha_elements[0].send_keys(captcha_value)
                        logger.info("✓ Captcha entered")
            except:
                pass

            # Click login
            for xp in ["//input[@id='ctl00_LoginUserControl1_btnLogin']", "//input[@type='submit']", "//button[@type='submit']"]:
                try:
                    btn = driver.find_element(By.XPATH, xp)
                    if btn.is_displayed():
                        btn.click()
                        logger.info("✓ Login button clicked")
                        time.sleep(3)
                        break
                except:
                    pass

        logger.info("="*60)
        logger.info("STEP 3: NAVIGATE TO NO-DUES FORM")
        logger.info("="*60)

        time.sleep(2)

        # Click Academic
        logger.info("Clicking Academic...")
        if not click_element_fast(driver, "//*[@id='ctl00_mainMenu']/ul/li[1]/a", "Academic"):
            click_element_fast(driver, "//a[contains(text(), 'Academic')]", "Academic (alt)")
        time.sleep(1)

        # Click Student Related
        logger.info("Clicking Student Related...")
        if not click_element_fast(driver, "/html/body/form/div[3]/header/nav/div[1]/div/div/div[1]/ul/li[1]/ul/li[1]/a", "Student Related"):
            click_element_fast(driver, "//a[contains(text(), 'Student Related')]", "Student Related (alt)")
        time.sleep(1)

        # Click Apply for No Dues
        logger.info("Clicking Apply for No Dues...")
        if not click_element_fast(driver, "//*[@id='ctl00_repLinks_ctl03_lbLink']", "Apply for No Dues"):
            click_element_fast(driver, "//a[contains(text(), 'Apply For No Dues')]", "Apply (alt)")
        time.sleep(2)

        # Click Print NoDues Form
        logger.info("Clicking Print NoDues Form...")
        initial_windows = len(driver.window_handles)
        if not click_element_fast(driver, "//*[@id='ctl00_ContentPlaceHolder1_btnNoduesForm']", "Print NoDues Form"):
            click_element_fast(driver, "//input[@value='Print']", "Print (alt)")
        
        time.sleep(2)

        # Switch to new tab/window if opened
        if len(driver.window_handles) > initial_windows:
            logger.info("Switching to new window...")
            driver.switch_to.window(driver.window_handles[-1])
            time.sleep(2)

        logger.info("="*60)
        logger.info("STEP 4: GENERATING PDF")
        logger.info("="*60)
        
        pdf_name = "NoDueReport.pdf"
        pdf_path = os.path.join(download_dir, pdf_name)
        
        # Save PDF from current page
        if save_pdf_from_active_page(driver, pdf_path):
            logger.info("✓ PDF saved successfully")
            return pdf_path
        else:
            # Try waiting for download
            logger.info("Attempting to capture downloaded file...")
            pdf_path = wait_for_file_download(download_dir)
            if pdf_path:
                return pdf_path
            logger.error("Failed to save PDF")
            return None

    except Exception as exc:
        logger.exception("Error: %s", exc)
        return None
    finally:
        logger.info("Closing browser...")
        try:
            driver.quit()
        except:
            pass


def show_gmail_setup():
    print("\n" + "="*60)
    print("GMAIL SETUP (Do this once)")
    print("="*60)
    print("""
1. Go to: https://myaccount.google.com/security
2. Enable "2-Step Verification"
3. Go to: https://myaccount.google.com/apppasswords
4. Select "Mail" and "Windows Computer"
5. Copy the 16-char password
6. Use it in this program

NOTE: Use App Password, NOT your regular Gmail password
""")
    print("="*60 + "\n")


def interactive_mode():
    show_gmail_setup()
    
    print("="*60)
    print("ST. JOSEPH'S COLLEGE - NO-DUES AUTOMATION")
    print("="*60 + "\n")
    
    erp_url = input("ERP Portal URL: ").strip()
    user = input("Username: ").strip()
    password = getpass.getpass("ERP Password: ")
    email_from = input("Gmail address: ").strip()
    email_password = getpass.getpass("Gmail App Password: ")
    email_to = input("Recipient email: ").strip()
    
    if not all([erp_url, user, password, email_from, email_password, email_to]):
        print("ERROR: All fields required!")
        return None
    
    print("\n" + "="*60)
    print("STARTING...\n")
    
    return {
        'erp_url': erp_url,
        'user': user,
        'password': password,
        'email_from': email_from,
        'email_password': email_password,
        'email_to': email_to,
    }


def main():
    config = interactive_mode()
    if not config:
        sys.exit(1)

    try:
        pdf_path = automate_erp_stjosephs(
            erp_url=config['erp_url'],
            user=config['user'],
            pwd=config['password'],
            email_from=config['email_from'],
            email_password=config['email_password'],
            email_to=config['email_to'],
        )

        if pdf_path and os.path.exists(pdf_path):
            logger.info("="*60)
            logger.info("STEP 5: SENDING EMAIL")
            logger.info("="*60)
            
            print("\nSending email...")
            
            final_pdf = rename_and_move_file(pdf_path, os.path.dirname(pdf_path))
            subject = "St. Joseph's College - No Dues Certificate"
            body = f"Dear Student,\n\nPlease find attached your No Dues Certificate.\n\nGenerated: {datetime.now().strftime('%d-%m-%Y %H:%M:%S')}\n\nRegards,\nERP System"
            
            if send_via_smtp_gmail(
                config['email_from'],
                config['email_password'],
                config['email_to'],
                subject,
                body,
                final_pdf,
            ):
                print("\n" + "="*60)
                print("✅ COMPLETE!")
                print("="*60)
                print(f"✓ PDF: {final_pdf}")
                print(f"✓ Email sent to: {config['email_to']}")
                print("="*60 + "\n")
            else:
                print("\n❌ Email failed - check Gmail App Password")
                sys.exit(1)
        else:
            print("\n❌ PDF generation failed")
            sys.exit(1)

    except Exception as e:
        logger.exception("Failed: %s", e)
        print(f"\n❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
