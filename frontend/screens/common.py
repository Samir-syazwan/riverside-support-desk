import time
import streamlit as st
from backend import graph as support
from backend import portal
from backend import db


CODE_KEYS = ["code_id", "code_email", "code_purpose", "code_minutes", "new_password_hash"]
RESET_KEYS = ["reset_user", "reset_email", "reset_until"]

@st.cache_resource
def get_graph():
    """ONE agent for the whole app, so a customer chat ticket waiting for a person shows up in the staff
    Pending approval tab, and the staff can finish it."""
    return support.build_graph()

def forget(keys:list):
    for key in keys:
        st.session_state.pop(key, None)

def log_in(fingerprint:str, email:str):
    forget(CODE_KEYS)
    forget(RESET_KEYS)
    st.session_state.user = fingerprint
    st.session_state.email = email.strip()      # kept only in memory for this visit, to e-mail formal replies
    st.session_state.last_active = time.time()

def log_out():
    if "user" in st.session_state:
        db.log(st.session_state.user, "logout")
    st.session_state.clear()          # forget everything about this visit (requirement 8)

def go_to_code_page(email:str, purpose:str, password_hash=None):
    code_id, minutes, error = portal.send_code(email, purpose)
    if error:
        st.error(error)
        return
    st.session_state.code_id = code_id
    st.session_state.code_email = email.strip()
    st.session_state.code_purpose = purpose
    st.session_state.code_minutes = minutes
    st.session_state.new_password_hash = password_hash   # only the hash is kept, never the password
    st.rerun()
