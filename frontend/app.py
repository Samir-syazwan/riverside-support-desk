"""
Riverside Gadgets: ONE app for customers and employees.

Everyone logs in on the same page. The account's role decides what they see:
    role NULL  -> customer portal (privacy notice first, then My orders | Product chat | Privacy)
    role 'emp' -> helpdesk (Pending approval | Dashboard | Ticket history), no privacy notice
New accounts are always customers. To make someone an employee: python -m backend.setup_database --make-staff <e-mail>

Run it from the repository root:
    streamlit run frontend/app.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # so 'backend' can be imported

import streamlit as st
from backend import portal
from backend import db

from screens import login
from screens import customer
from screens import helpdesk
from screens.common import log_out


# The role is read from the database on every page load, so a change in pgAdmin works straight away
role = db.account_role(st.session_state.user) if "user" in st.session_state else None
st.set_page_config(page_title="Riverside Gadgets", page_icon=":package:",
                   layout="wide" if role == "emp" else "centered")

if "user" in st.session_state:
    if "email" not in st.session_state:
        # A session from an older version of the app (before the e-mail was kept): ask to log in again
        log_out()
        st.info("Please log in again.")
    elif portal.is_idle(st.session_state.last_active):
        log_out()
        st.info(f"You were logged out after {portal.IDLE_MINUTES} minutes without activity.")
    else:
        st.session_state.last_active = time.time()

if "session_ref" not in st.session_state:
    st.session_state.session_ref = portal.new_visit_ref()

with st.sidebar:
    if "user" in st.session_state:
        st.success("Logged in as an employee." if role == "emp" else "Logged in as a customer.")
        if st.button("Log out"):
            log_out()
            st.rerun()

# ---------- Show the right screen ----------
if "user" in st.session_state:
    if role == "emp":
        helpdesk.show()
    else:
        customer.show(st.session_state.user)
else:
    st.title("Riverside Gadgets")
    if "reset_user" in st.session_state:
        login.new_password_page()
    elif "code_id" in st.session_state:
        login.code_page()
    else:
        login.start_page()
