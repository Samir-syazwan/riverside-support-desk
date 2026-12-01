"""
Database functions for the customer portal (tables are in database/schema.sql).

How it keeps data safe:
- We never save an e-mail address. We save a "fingerprint" of it, made with a secret key (EMAIL_HASH_KEY).
- We never save a password. We save a salted scrypt hash of it.
- Values always go into SQL as :name parameters, never pasted into the SQL text (this stops SQL injection).

Needs in .env:
    DATABASE_URL=postgresql+psycopg://support_app:<password>@localhost:5432/riverside
    EMAIL_HASH_KEY=<64 random characters>   (never change it, or old fingerprints stop matching)
"""
import hashlib
import hmac
import json
import os
import secrets

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

from . import tools

load_dotenv()
engine = create_engine(os.environ["DATABASE_URL"])
SECRET_KEY = os.environ["EMAIL_HASH_KEY"].encode()

# ----- Security settings: change the numbers here -----
CODE_MINUTES = 10              # a sign-up code works for 10 minutes (forgot password uses RESET_EXPIRY_MINUTES in .env)
CODE_TRIES = 5                 # wrong guesses allowed for one code
CODES_PER_15_MIN = 3           # codes one e-mail can ask for in 15 minutes
RESETS_PER_DAY = 3             # password resets one e-mail can ask for in 24 hours  (requirement 6)
WRONG_PASSWORDS_PER_MIN = 3    # wrong passwords allowed in 1 minute                 (requirement 5)
WRONG_PASSWORDS_LOCK = 5       # this many wrong passwords in 15 minutes locks the account for 15 minutes
MIN_PASSWORD_LENGTH = 8


def run(sql, **values):
    """Run one SQL command. Returns the rows as a list of dictionaries (empty list if there are none)."""
    with engine.begin() as conn:
        result = conn.execute(text(sql), values)
        if result.returns_rows:
            return [dict(row) for row in result.mappings()]
        return []


# ---------- Fingerprints and passwords ----------

def email_fingerprint(email):
    """Same e-mail (any capital letters) always gives the same fingerprint. It cannot be turned back."""
    email = email.strip().lower()
    return hmac.new(SECRET_KEY, email.encode(), hashlib.sha256).hexdigest()


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)
    return "scrypt$" + salt.hex() + "$" + digest.hex()


def password_is_correct(password, saved_hash):
    parts = saved_hash.split("$")
    salt, saved_digest = bytes.fromhex(parts[-2]), parts[-1]
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)
    return hmac.compare_digest(digest.hex(), saved_digest)


FAKE_HASH = hash_password("not-a-real-password")   # used so an unknown e-mail takes as long as a real check


def password_problem(password, confirm, email):
    """Returns what is wrong with a new password, or None if it is fine."""
    if password != confirm:
        return "The two passwords are not the same."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters."
    if password.strip().lower() == email.strip().lower():
        return "Do not use your e-mail address as the password."
    return None


# ---------- Access log (also used to count tries) ----------

def log(fingerprint, event):
    run("INSERT INTO access_log (email_hash, event) VALUES (:fp, :event)", fp=fingerprint, event=event)


def count_events(fingerprint, event, minutes):
    """How many times this event happened for this e-mail in the last `minutes` minutes."""
    rows = run("""
        SELECT count(*) AS n FROM access_log
        WHERE email_hash = :fp AND event = :event
          AND created_at > now() - make_interval(mins => :minutes)
    """, fp=fingerprint, event=event, minutes=minutes)
    return rows[0]["n"]


def count_wrong_passwords(fingerprint, minutes):
    """Wrong passwords in the last `minutes` minutes, not counting those before the last password change."""
    rows = run("""
        SELECT count(*) AS n FROM access_log
        WHERE email_hash = :fp AND event = 'wrong_password'
          AND created_at > now() - make_interval(mins => :minutes)
          AND created_at > COALESCE((SELECT max(created_at) FROM access_log
                                     WHERE email_hash = :fp AND event = 'password_saved'), '-infinity')
    """, fp=fingerprint, minutes=minutes)
    return rows[0]["n"]


# ---------- 6-digit codes (for sign up and forgot password) ----------

def hash_code(code_id, code):
    return hmac.new(SECRET_KEY, f"{code_id}:{code}".encode(), hashlib.sha256).hexdigest()


def create_code(email, purpose, minutes=CODE_MINUTES):
    """purpose is "signup" or "reset". minutes = how long the code works.
    Returns (code_id, code, None) when allowed, or (None, None, error message) when a limit is reached."""
    fingerprint = email_fingerprint(email)

    if count_events(fingerprint, "code_sent", 15) >= CODES_PER_15_MIN:
        return None, None, "Too many codes asked for. Please wait 15 minutes."
    if purpose == "reset" and count_events(fingerprint, "reset_requested", 24 * 60) >= RESETS_PER_DAY:
        return None, None, f"You can reset your password only {RESETS_PER_DAY} times in 24 hours. Please try again tomorrow."

    code = f"{secrets.randbelow(1000000):06d}"     # secrets (not random) so it cannot be guessed
    code_id = secrets.token_urlsafe(16)
    run("""
        INSERT INTO challenges (id, email_hash, code_hash, expires_at)
        VALUES (:id, :fp, :code_hash, now() + make_interval(mins => :minutes))
    """, id=code_id, fp=fingerprint, code_hash=hash_code(code_id, code), minutes=minutes)

    log(fingerprint, "code_sent")
    if purpose == "reset":
        log(fingerprint, "reset_requested")
    return code_id, code, None


def check_code(code_id, code):
    """Returns the e-mail fingerprint if the code is right, otherwise None."""
    # Count this try, but only if the code is still unused, not expired and has tries left
    rows = run("""
        UPDATE challenges SET tries = tries + 1
        WHERE id = :id AND used = false AND expires_at > now() AND tries < :max_tries
        RETURNING email_hash, code_hash
    """, id=code_id, max_tries=CODE_TRIES)
    if not rows:
        return None

    fingerprint = rows[0]["email_hash"]
    if not hmac.compare_digest(rows[0]["code_hash"], hash_code(code_id, code.strip())):
        log(fingerprint, "code_wrong")
        return None

    run("UPDATE challenges SET used = true WHERE id = :id", id=code_id)
    return fingerprint


# ---------- Accounts ----------

def account_exists(fingerprint):
    rows = run("SELECT 1 FROM accounts WHERE email_hash = :fp", fp=fingerprint)
    return len(rows) > 0


def account_role(fingerprint):
    """None = customer, "emp" = employee. Read fresh from the database every time it is needed."""
    rows = run("SELECT role FROM accounts WHERE email_hash = :fp", fp=fingerprint)
    return rows[0]["role"] if rows else None


def save_password(fingerprint, password_hash):
    """Creates the account, or changes its password. Only call this after check_code() said yes."""
    run("""
        INSERT INTO accounts (email_hash, password_hash) VALUES (:fp, :ph)
        ON CONFLICT (email_hash) DO UPDATE SET password_hash = :ph, password_changed_at = now()
    """, fp=fingerprint, ph=password_hash)
    log(fingerprint, "password_saved")


def login(email, password):
    """Returns (fingerprint, None) when the login works, or (None, error message)."""
    fingerprint = email_fingerprint(email)

    if count_wrong_passwords(fingerprint, 1) >= WRONG_PASSWORDS_PER_MIN:
        return None, "Too many wrong passwords. Please wait 1 minute and try again."
    if count_wrong_passwords(fingerprint, 15) >= WRONG_PASSWORDS_LOCK:
        return None, "This account is locked for 15 minutes because of too many wrong passwords."

    rows = run("SELECT password_hash FROM accounts WHERE email_hash = :fp", fp=fingerprint)
    if rows and password_is_correct(password, rows[0]["password_hash"]):
        run("UPDATE accounts SET last_login_at = now() WHERE email_hash = :fp", fp=fingerprint)
        log(fingerprint, "login_ok")
        return fingerprint, None

    if not rows:
        password_is_correct(password, FAKE_HASH)    # same waiting time, so nobody can tell the account is missing
    log(fingerprint, "wrong_password")
    return None, "Wrong e-mail or password."


# ---------- Orders (from data/orders.json, the shop's order list) ----------

def orders_for(fingerprint):
    """Every order placed with this e-mail, and nobody else's."""
    all_orders = json.loads((tools.DATA / "orders.json").read_text(encoding="utf-8"))
    return [order for order in all_orders if email_fingerprint(order["customer_email"]) == fingerprint]


# ---------- Privacy notice and consent ----------

def save_notice(version, body):
    run("INSERT INTO notices (version, body) VALUES (:v, :b) ON CONFLICT (version) DO NOTHING", v=version, b=body)


def record_notice_read(session_ref, version, fingerprint=None):
    run("INSERT INTO acknowledgements (session_ref, email_hash, notice_version, language) VALUES (:s, :fp, :v, 'en')",
        s=session_ref, fp=fingerprint, v=version)


def has_read_notice(fingerprint, version):
    """True if this account already confirmed this version of the privacy notice."""
    rows = run("SELECT 1 FROM acknowledgements WHERE email_hash = :fp AND notice_version = :v LIMIT 1",
               fp=fingerprint, v=version)
    return len(rows) > 0


def give_consent(session_ref, fingerprint, version):
    run("""
        INSERT INTO consents (session_ref, email_hash, purpose, notice_version, language)
        VALUES (:s, :fp, 'ai_chat', :v, 'en')
    """, s=session_ref, fp=fingerprint, v=version)
    log(fingerprint, "consent_given")


def consent_date(fingerprint):
    """When the customer agreed to the AI chat, or None if they have not (or withdrew)."""
    rows = run("""
        SELECT given_at FROM consents
        WHERE email_hash = :fp AND purpose = 'ai_chat' AND withdrawn_at IS NULL
        ORDER BY given_at DESC LIMIT 1
    """, fp=fingerprint)
    return rows[0]["given_at"] if rows else None


def withdraw_consent(fingerprint):
    run("UPDATE consents SET withdrawn_at = now() WHERE email_hash = :fp AND withdrawn_at IS NULL", fp=fingerprint)
    log(fingerprint, "consent_withdrawn")
