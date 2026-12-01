import streamlit as st
from backend import graph as support
from backend import tickets
from langfuse import get_client

from backend import tracing
from backend import gmail_tool

from screens.common import get_graph


STATUS_LABELS = {"pending": "Waiting for a person", "sent": "Reply sent", "escalated": "Escalated to team lead"}
DECISION_LABELS = {"auto": "sent by the agent", "approved": "approved by staff", "edited": "edited by staff",
                   "rejected": "rejected by staff"}

def langfuse_links(thread_id:str):
    """Langfuse trace links for this ticket (only while the app has been running since the ticket came in)."""
    if not tracing.tracing_on():
        return []
    return [get_client().get_trace_url(trace_id=t) for t in tracing.TRACE_IDS.get(thread_id, [])]

def show_update(node:str, changes:dict, box):
    box.write(f"**{support.NODE_TITLES[node]}**: {' '.join(changes.get('log',[]))}")

def stream_into_status(stream, label:str):
    with st.status(label, expanded=True) as status:
        try:
            for update in stream:
                for node, changes in update.items():
                    if node != "__interrupt__":
                        show_update(node,changes,st)
            status.update(label="Agent step finished", state="complete", expanded=False)
        except gmail_tool.MailError as error:
            status.update(label="Not send", state="error", expanded=True)
            st.error(str(error))

def save_ticket(app_graph, thread:str, staff=None):
    """Save this agent run in the tickets table."""
    values = support.case_state(app_graph, thread)
    status = tickets.status_of(values, support.pending_review(app_graph, thread) is not None)
    if status:
        tickets.save(thread, values, status, staff)


# ---------- Employee (role 'emp'): the helpdesk ----------
def show():
    app_graph = get_graph()

    with st.sidebar:
        if tracing.tracing_on():
            st.success("Langfuse tracing: ON")
        else:
            st.info("Langfuse tracing: OFF (add keys to .env)")
        st.header("Support Desk Agent")
        st.markdown("**How the agent handles a customer chat**")
        st.markdown(
            "1. Chat or e-mail? Simple questions are answered in the chat \n"
            "2. Triage: AI agent reads the message \n"
            "3. Look up the order \n"
            "4. Find any relevant policy \n"
            "5. Draft an e-mail reply \n"
            "6. Check the risk rules \n"
            "7. Send, or wait here for a person \n"
            "8. Person approves (send) or rejects (escalate)"
        )
        st.caption(f"Always a person: a refund over RM {support.REFUND_LIMIT_RM}, a refund without a matching order, "
                   "or a legal word. Angry or urgent tickets are sent by the agent only when the reply is just an "
                   "acknowledgement (no decision in it).")

    st.title("Customer ticket support desk")
    waiting = tickets.pending()
    pending_tab, dashboard_tab, history_tab = st.tabs([f"Pending approval ({len(waiting)})", "Dashboard", "Ticket history"])

    with pending_tab:
        pending_approval(app_graph, waiting)
    with dashboard_tab:
        work_dashboard()
    with history_tab:
        ticket_history()


# ---------- Tab 1: tickets waiting for a person ----------
def pending_approval(app_graph, waiting:list):
    if "done_message" in st.session_state:
        st.success(st.session_state.pop("done_message"))
    if not waiting:
        st.info("Nothing is waiting for approval. Customer chats the agent can handle by itself never appear here.")
        return

    choice = st.selectbox("Choose a ticket (oldest first)", range(len(waiting)),
                          format_func=lambda i: f"#{waiting[i]['id']} · {waiting[i]['created_at']:%d %b %H:%M} · "
                                                f"{waiting[i]['category'] or '-'} · {waiting[i]['summary'] or ''}")
    t = waiting[choice]

    c1, c2, c3 = st.columns(3)
    c1.metric("Customer", t["customer_email"])
    c2.metric("Order", t["order_id"] or "-")
    c3.metric("Urgency", t["urgency"] or "-")
    st.warning("Why a person must decide: " + " | ".join(t["risk_reasons"]))
    st.text_area("What the customer wrote", value=t["ticket"], height=120, disabled=True, key=f"ticket_{t['id']}")
    text = st.text_area("Draft reply (edit if you need)", value=t["draft"] or "", height=240, key=f"draft_{t['id']}")
    note = st.text_input("Note (used when rejecting)", key=f"note_{t['id']}")

    b1, b2 = st.columns(2)
    approve = b1.button("Approve and send", type="primary", width="stretch", key=f"approve_{t['id']}")
    reject = b2.button("Reject and escalate", width="stretch", key=f"reject_{t['id']}")
    if approve or reject:
        finish_ticket(app_graph, t, "approve" if approve else "reject", text, note)


def finish_ticket(app_graph, t:dict, action:str, text:str, note:str):
    staff = st.session_state.user
    thread = t["thread_id"]
    if support.pending_review(app_graph, thread):
        # The agent run is still in memory: let the agent finish it (send or escalate, with Langfuse tracing)
        answer = {"action": action, "text": text, "note": note}
        stream_into_status(support.resume_case(app_graph, thread, answer), "Finishing the case...")
        save_ticket(app_graph, thread, staff)
        values = support.case_state(app_graph, thread)
        message = values.get("delivery") or "Escalated to a team lead. No reply was sent."
    else:
        # The app was restarted, so the agent run is gone: finish it straight from the saved ticket
        try:
            message = tickets.finish_without_agent(t, action, text, staff)
        except gmail_tool.MailError as error:
            st.error(str(error))
            return
    st.session_state.done_message = f"Ticket #{t['id']}: {message}"
    st.rerun()


# ---------- Tab 2: dashboard of the work ----------
def work_dashboard():
    counts = tickets.dashboard()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Completed today", counts["done_today"])
    c2.metric("Completed yesterday", counts["done_yesterday"])
    c3.metric("Completed past 7 days", counts["done_week"])
    c4.metric("Pending (new today)", counts["pending_today"])
    st.caption(f"All tickets still pending: {counts['pending_all']}. Completed = sent or escalated. Times are Malaysia time.")

    st.subheader("Completed per day")
    st.bar_chart(tickets.done_per_day(), x="day", y="completed")


# ---------- Tab 3: every ticket ----------
def ticket_history():
    status = st.radio("Show", ["all", "pending", "sent", "escalated"], horizontal=True,
                      format_func=lambda s: "All" if s == "all" else STATUS_LABELS[s], key="history_status")
    rows = tickets.history(status)
    if not rows:
        st.info("No tickets yet. They appear here when a customer's chat message needs an e-mail reply.")
        return

    st.caption(f"Newest first (up to 50). Showing {len(rows)}.")
    for t in rows:
        title = f"#{t['id']} · {t['created_at']:%d %b %H:%M} · {STATUS_LABELS[t['status']]} · {t['summary'] or ''}"
        with st.expander(title):
            st.markdown(f"**Customer:** {t['customer_email']}  |  **Order:** {t['order_id'] or '-'}  |  "
                        f"**Category:** {t['category'] or '-'}  |  **Urgency:** {t['urgency'] or '-'}")
            if t["risk_reasons"]:
                st.caption("Risk rules hit: " + " | ".join(t["risk_reasons"]))
            st.markdown("**What the customer wrote**")
            st.text(t["ticket"])
            if t["final_reply"]:
                st.markdown("**Reply sent**")
                st.text(t["final_reply"])
            elif t["draft"]:
                st.markdown("**Draft reply**")
                st.text(t["draft"])
            done = f" on {t['completed_at']:%d %b %H:%M}" if t["completed_at"] else ""
            who = " (you)" if t["handled_by"] and t["handled_by"] == st.session_state.user else ""
            st.caption(f"Outcome: {STATUS_LABELS[t['status']]}{done}"
                       + (f", {DECISION_LABELS.get(t['decision'], t['decision'])}{who}" if t["decision"] else ""))
            for i, url in enumerate(langfuse_links(t["thread_id"]), 1):
                st.link_button(f"Open Langfuse trace {i}", url)
