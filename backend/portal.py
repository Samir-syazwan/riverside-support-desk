"""
Logic for login and the customer portal (no screens here).
screens/login.py and screens/customer.py draw the screens and call these functions,
the same way screens/helpdesk.py calls graph.py.
"""
import os
import secrets
import time

from dotenv import load_dotenv

from . import db
from . import gmail_tool

load_dotenv()

NOTICE_VERSION = "portal-2026-12-v6"   # change this whenever the notice text changes
IDLE_MINUTES = 30                      # log out after 30 minutes without activity
CHAT_LIMIT = 30                        # chat questions per visit (keeps AI costs down)
RESET_MINUTES = int(os.getenv("RESET_EXPIRY_MINUTES"))   # forgot password: code + new password page (from .env)

ACCOUNT_EXISTS = "An account with this e-mail already exists. Please log in, or use Forgot password."
NO_ACCOUNT = "There is no account with this e-mail. Please use Create account."
WRONG_CODE = "That code is wrong or has expired."

NOTICE = """
**Privacy notice**

To give you an account and show you your orders, Riverside Gadgets uses your e-mail address and the password you choose.

- For your account we do **not** save your e-mail address, only a coded fingerprint of it.
- We do **not** save your password, only a scrambled version that cannot be turned back.
- If a chat message needs a formal reply (a problem, refund or complaint), it becomes a support ticket:
  we keep the message and your e-mail address with that ticket so our team can reply to you by e-mail.
- To check the e-mail is yours, we send a one-time code to it when you create an account or reset your password.
- We keep a record of logins (date and time) to protect your account.
- If you use the product chat, your questions and order details (not your name or e-mail) go to an AI service,
  which may be outside Malaysia. Simple chat messages are not saved. We ask for your consent first; you can withdraw it any time.
- To see or correct your data, or withdraw consent, contact our support team.

---

**Notis privasi**

Untuk memberi anda akaun dan menunjukkan pesanan anda, Riverside Gadgets menggunakan alamat e-mel anda dan kata laluan yang anda pilih.

- Untuk akaun anda, kami **tidak** menyimpan alamat e-mel anda, hanya cap jari berkod daripadanya.
- Kami **tidak** menyimpan kata laluan anda, hanya versi bercampur yang tidak boleh diterbalikkan.
- Jika mesej sembang memerlukan jawapan rasmi (masalah, bayaran balik atau aduan), ia menjadi tiket sokongan:
  kami menyimpan mesej itu dan alamat e-mel anda bersama tiket tersebut supaya pasukan kami boleh membalas melalui e-mel.
- Untuk memastikan e-mel itu milik anda, kami menghantar kod sekali guna apabila anda membuat akaun atau menetapkan semula kata laluan.
- Kami menyimpan rekod log masuk (tarikh dan masa) untuk melindungi akaun anda.
- Jika anda menggunakan sembang produk, soalan dan butiran pesanan anda (bukan nama atau e-mel) dihantar kepada perkhidmatan AI,
  yang mungkin di luar Malaysia. Mesej sembang biasa tidak disimpan. Kami meminta persetujuan anda dahulu; anda boleh menarik baliknya bila-bila masa.
- Untuk melihat atau membetulkan data anda, atau menarik balik persetujuan, hubungi pasukan sokongan kami.
"""


# ---------- Visit ----------

def new_visit_ref():
    """Random reference for this visit (used for the notice and consent records)."""
    return secrets.token_urlsafe(16)

def is_idle(last_active:float):
    return time.time() - last_active > IDLE_MINUTES * 60

def notice_read(session_ref:str, fingerprint:str):
    """Record that this customer confirmed the current privacy notice."""
    db.save_notice(NOTICE_VERSION, NOTICE)
    db.record_notice_read(session_ref, NOTICE_VERSION, fingerprint)

def has_read_notice(fingerprint:str):
    return db.has_read_notice(fingerprint, NOTICE_VERSION)


# ---------- Create account and forgot password ----------

def check_signup(email:str, password:str, confirm:str):
    """Returns what is wrong, or None if the account can be created."""
    if db.account_exists(db.email_fingerprint(email)):
        return ACCOUNT_EXISTS
    return db.password_problem(password, confirm, email)

def check_reset(email:str):
    """Returns what is wrong, or None if a reset code can be sent."""
    if not db.account_exists(db.email_fingerprint(email)):
        return NO_ACCOUNT
    return None

def send_code(email:str, purpose:str):
    """Make a 6-digit code and e-mail it. purpose is "signup" or "reset".
    Returns (code_id, minutes, None), or (None, minutes, error message)."""
    minutes = RESET_MINUTES if purpose == "reset" else db.CODE_MINUTES
    code_id, code, error = db.create_code(email, purpose, minutes)
    if error:
        return None, minutes, error
    try:
        gmail_tool.send_email(email.strip(), "Your Riverside Gadgets code",
                              f"Your code is {code}.\n\nIt works for {minutes} minutes. "
                              "If you did not ask for it, you can ignore this e-mail.\n\nRiverside Gadgets Support")
    except gmail_tool.MailError:
        return None, minutes, "We could not send the e-mail right now. The email is wrong format. Please try again."
    return code_id, minutes, None

def confirm_code(code_id:str, code:str, purpose:str, password_hash=None):
    """Check the 6-digit code. For sign-up, also create the account.
    Returns (fingerprint, None), or (None, error message)."""
    fingerprint = db.check_code(code_id, code)
    if fingerprint is None:
        return None, WRONG_CODE
    if purpose == "signup":
        if db.account_exists(fingerprint):          # someone made the account while this code was waiting
            return None, ACCOUNT_EXISTS
        db.save_password(fingerprint, password_hash)
    return fingerprint, None

def reset_deadline():
    """Time by which the new password must be set, after the reset code was right."""
    return time.time() + RESET_MINUTES * 60

def save_new_password(fingerprint:str, email:str, password:str, confirm:str):
    """Returns what is wrong, or None when the new password was saved."""
    problem = db.password_problem(password, confirm, email)
    if problem:
        return problem
    db.save_password(fingerprint, db.hash_password(password))
    return None


# ---------- Logged in ----------

def order_rows(orders:list):
    """The orders as rows for the "My orders" table."""
    return [{"Order": o["order_id"], "Item": o["item"], "Amount (RM)": o["amount_rm"], "Status": o["status"],
             "Tracking": o.get("tracking") or "-", "Ordered": f"{o['ordered_days_ago']} days ago"} for o in orders]

def give_consent(session_ref:str, user:str):
    db.give_consent(session_ref, user, NOTICE_VERSION)
