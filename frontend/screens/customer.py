import streamlit as st
from backend import graph as support
from backend import portal
from backend import db
from backend import product_chat
from backend import tickets

from screens.common import get_graph


def ask_agent(question:str):
    """Send the chat message to the agent. It either answers in the chat, or handles it as an e-mail ticket."""
    app_graph = get_graph()
    thread = support.new_thread_id()
    try:
        # Runs through the harness: input check first, one retry for temporary AI errors
        support.run_case(app_graph, thread, question, st.session_state.email,
                         source="chat", chat_history=st.session_state.chat)
    except Exception:
        return "Sorry, we could not handle this right now. Please try again later."

    values = support.case_state(app_graph, thread)
    if values.get("channel") in ("chat", "blocked"):
        return values.get("chat_reply") or "Sorry, I could not answer that. Please try again."

    # It needed a formal reply: save it as a ticket for the helpdesk, and tell the customer what happens next
    status = tickets.status_of(values, support.pending_review(app_graph, thread) is not None)
    if status:
        tickets.save(thread, values, status)
    if status == "sent":
        return "This needs a formal reply, so we have e-mailed you about it. Please check your inbox (and spam folder)."
    if status == "pending":
        return "This needs a formal reply. Our support team is checking it and will e-mail you soon."
    return "Sorry, we could not finish this right now. Please try again later."


# ---------- Customers only: the privacy notice, until they confirm the current version ----------
def notice_page(user:str):
    st.title("Privacy notice")
    st.markdown(portal.NOTICE)
    if st.button("I have read this notice", type="primary"):
        portal.notice_read(st.session_state.session_ref, user)
        st.rerun()


REQUEST_STATUS = {"pending": "Our team is checking it", "sent": "Reply e-mailed to you",
                  "escalated": "Passed to a team lead, who will contact you"}

# ---------- My requests: chat messages that needed an e-mail reply ----------
def my_requests():
    rows = tickets.for_customer(st.session_state.email)
    if not rows:
        st.info("No requests yet. When a chat message needs a formal e-mail reply (a problem, refund or complaint), "
                "it appears here so you can follow it.")
        return
    for r in rows:
        title = f"{r['created_at']:%d %b %Y %H:%M} · {REQUEST_STATUS[r['status']]}"
        if r["order_id"]:
            title += f" · {r['order_id']}"
        with st.expander(title):
            st.markdown("**You wrote:**")
            st.text(r["ticket"])
            if r["status"] == "sent" and r["final_reply"]:
                st.markdown(f"**Our reply** (e-mailed on {r['completed_at']:%d %b %Y %H:%M}):")
                st.text(r["final_reply"])
            elif r["status"] == "pending":
                st.caption("Our support team is checking this request and will e-mail you soon.")
            else:
                st.caption("A team lead is handling this request and will contact you.")


# ---------- Customer (role NULL): My orders | My requests | Product chat | Privacy ----------
def show(user:str):
    if not portal.has_read_notice(user):
        notice_page(user)
        return

    st.title("My orders")
    orders = db.orders_for(user)
    orders_tab, requests_tab, chat_tab, privacy_tab = st.tabs(["My orders", "My requests", "Product chat", "Privacy"])

    with orders_tab:
        if orders:
            st.dataframe(portal.order_rows(orders), hide_index=True)
        else:
            st.info("No orders found for this e-mail yet.")

    with chat_tab:
        if not orders:
            st.info("The product chat opens once you have an order with us.")
        elif db.consent_date(user) is None:
            st.write("Ask about the products you bought: delivery, tracking, returns, warranty or how to use them.")
            st.caption("Your questions and order details (not your name or e-mail) are sent to an AI service, which may be "
                       "outside Malaysia. Simple questions are answered here; problems, refunds and complaints are answered "
                       "by e-mail and kept as a support ticket. The AI can make mistakes and cannot approve large refunds.")
            if st.button("I agree, start the chat", type="primary"):
                portal.give_consent(st.session_state.session_ref, user)
                st.rerun()
        else:
            if "chat" not in st.session_state:
                st.session_state.chat = []
            messages_box = st.container()         # sits ABOVE the chat input, so new messages appear above it too
            with messages_box:
                for message in st.session_state.chat:
                    with st.chat_message(message["role"]):
                        st.write(message["content"])

            if len(st.session_state.chat) >= portal.CHAT_LIMIT * 2:
                st.info("You have reached the chat limit for this visit. Please come back later.")
            else:
                question = st.chat_input("Ask about your products...", max_chars=product_chat.MAX_CHARS)
                if question:
                    with messages_box:
                        with st.chat_message("user"):
                            st.write(question)
                        with st.chat_message("assistant"):
                            with st.spinner("Thinking..."):
                                reply = ask_agent(question)
                            st.write(reply)
                    st.session_state.chat.append({"role": "user", "content": question})
                    st.session_state.chat.append({"role": "assistant", "content": reply})
                    db.log(user, "chat_message")      # only that a message was sent, never what it said

    # Filled AFTER the chat, so a request made in the chat just now already shows up here
    with requests_tab:
        my_requests()

    with privacy_tab:
        st.subheader("Consent for the AI product chat")
        given = db.consent_date(user)
        if given is None:
            st.write("You have not agreed to the AI product chat.")
        else:
            st.write(f"You agreed on {given:%d %b %Y}.")
            if st.button("Withdraw my consent"):
                db.withdraw_consent(user)
                st.session_state.pop("chat", None)
                st.success("Your consent has been withdrawn. The product chat is now closed.")
