import time
import streamlit as st
from backend import portal
from backend import db

from screens.common import CODE_KEYS, RESET_KEYS, forget, log_in, go_to_code_page


# ---------- Start page: Log in | Create account | Forgot password ----------
def start_page():
    login_tab, signup_tab, forgot_tab = st.tabs(["Log in", "Create account", "Forgot password"])

    with login_tab:
        with st.form("login_form"):
            email = st.text_input("E-mail", key="login_email")
            password = st.text_input("Password", type="password", key="login_password")
            clicked = st.form_submit_button("Log in", type="primary")
        if clicked and email and password:
            fingerprint, error = db.login(email, password)
            if error:
                st.error(error)
            else:
                log_in(fingerprint, email)
                st.rerun()

    with signup_tab:
        with st.expander("Privacy notice / Notis privasi (please read before creating an account)"):
            st.markdown(portal.NOTICE)
        with st.form("signup_form"):
            email = st.text_input("E-mail", key="signup_email")
            password = st.text_input("Password (at least 8 characters)", type="password", key="signup_password")
            confirm = st.text_input("Type the password again", type="password", key="signup_confirm")
            agreed = st.checkbox("I have read the privacy notice", key="signup_notice")
            clicked = st.form_submit_button("Create account", type="primary")
        if clicked and email:
            error = portal.check_signup(email, password, confirm)
            if not agreed:
                st.error("Please read the privacy notice and tick the box.")
            elif error:
                st.error(error)
            else:
                go_to_code_page(email, "signup", db.hash_password(password))

    with forgot_tab:
        with st.form("forgot_form"):
            email = st.text_input("E-mail", key="forgot_email")
            clicked = st.form_submit_button("Send me a code", type="primary")
        if clicked and email:
            error = portal.check_reset(email)
            if error:
                st.error(error)
            else:
                go_to_code_page(email, "reset")


# ---------- A code was e-mailed: type it ----------
def code_page():
    purpose = st.session_state.code_purpose
    st.subheader("Create account" if purpose == "signup" else "Forgot password")
    st.info(f"We sent a 6-digit code to {st.session_state.code_email}. "
            f"It works for {st.session_state.code_minutes} minutes. Check your spam folder too.")
    with st.form("code_form"):
        code = st.text_input("6-digit code", max_chars=6, key="code")
        clicked = st.form_submit_button("Confirm", type="primary")
    if clicked:
        fingerprint, error = portal.confirm_code(st.session_state.code_id, code, purpose,
                                                 st.session_state.new_password_hash)
        if error:
            st.error(error)
            if error == portal.ACCOUNT_EXISTS:
                forget(CODE_KEYS)
        elif purpose == "signup":
            portal.notice_read(st.session_state.session_ref, fingerprint)   # they ticked the notice box
            log_in(fingerprint, st.session_state.code_email)
            st.rerun()
        else:
            st.session_state.reset_user = fingerprint
            st.session_state.reset_email = st.session_state.code_email
            st.session_state.reset_until = portal.reset_deadline()
            forget(CODE_KEYS)
            st.rerun()
    if st.button("Start again"):
        forget(CODE_KEYS)
        st.rerun()


# ---------- Forgot password: the code was right, set a new password ----------
def new_password_page():
    st.subheader("Set a new password")
    if time.time() > st.session_state.reset_until:
        forget(RESET_KEYS)
        st.error(f"This page expired after {portal.RESET_MINUTES} minutes. Please ask for a new code.")
        if st.button("Back to start"):
            st.rerun()
        return

    st.success("Code accepted. Choose your new password.")
    with st.form("new_password_form"):
        new_password = st.text_input("New password (at least 8 characters)", type="password", key="reset_password")
        confirm = st.text_input("Type the new password again", type="password", key="reset_confirm")
        clicked = st.form_submit_button("Save new password", type="primary")
    if clicked:
        error = portal.save_new_password(st.session_state.reset_user, st.session_state.reset_email, new_password, confirm)
        if error:
            st.error(error)
        else:
            log_in(st.session_state.reset_user, st.session_state.reset_email)
            st.rerun()
    if st.button("Cancel"):
        forget(RESET_KEYS)
        st.rerun()
