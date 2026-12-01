"""
Helpdesk tickets in the database (no screens here): save each agent run, list the ones waiting for a person,
finish them, and count the work for the dashboard. screens/helpdesk.py calls these functions.
"""
from . import db
from . import gmail_tool

TIMEZONE = "Asia/Kuala_Lumpur"     # "today" and "yesterday" use Malaysia time


def status_of(values:dict, waiting_for_person:bool):
    """Turn the agent's state into a ticket status, or None if the run did not finish (for example an error)."""
    if waiting_for_person:
        return "pending"
    if values.get("decision") == "rejected":
        return "escalated"
    if values.get("delivery"):
        return "sent"
    return None


def save(thread_id:str, values:dict, status:str, staff=None):
    """Create or update the ticket for this agent run."""
    order = values.get("order") or {}
    db.run("""
        INSERT INTO tickets (thread_id, customer_email, ticket, order_id, category, urgency, sentiment, summary,
                             risk_reasons, draft, final_reply, status, decision, delivery, handled_by, completed_at)
        VALUES (:thread_id, :email, :ticket, :order_id, :category, :urgency, :sentiment, :summary,
                :reasons, :draft, :final_reply, :status, :decision, :delivery, :staff,
                CASE WHEN :status = 'pending' THEN NULL ELSE now() END)
        ON CONFLICT (thread_id) DO UPDATE SET
            final_reply = EXCLUDED.final_reply, status = EXCLUDED.status, decision = EXCLUDED.decision,
            delivery = EXCLUDED.delivery, handled_by = COALESCE(EXCLUDED.handled_by, tickets.handled_by),
            completed_at = CASE WHEN EXCLUDED.status = 'pending' THEN NULL ELSE COALESCE(tickets.completed_at, now()) END
    """, thread_id=thread_id, email=values.get("customer_email", ""), ticket=values.get("ticket", ""),
        order_id=order.get("order_id"), category=values.get("category"), urgency=values.get("urgency"),
        sentiment=values.get("sentiment"), summary=values.get("summary"), reasons=values.get("risk_reasons") or [],
        draft=values.get("draft"), final_reply=values.get("final_reply"), status=status,
        decision=values.get("decision"), delivery=values.get("delivery"), staff=staff)


def pending():
    """Tickets waiting for a person, oldest first."""
    return db.run("""
        SELECT id, thread_id, customer_email, ticket, order_id, category, urgency, summary, risk_reasons, draft, created_at
        FROM tickets WHERE status = 'pending' ORDER BY created_at
    """)


def finish_without_agent(ticket:dict, action:str, text:str, staff:str):
    """Approve or reject a pending ticket directly (used when the agent run is no longer in memory,
    for example after the app was restarted). action is "approve" or "reject"."""
    if action == "reject":
        db.run("""UPDATE tickets SET status = 'escalated', decision = 'rejected', handled_by = :staff,
                  completed_at = now() WHERE id = :id AND status = 'pending'""", staff=staff, id=ticket["id"])
        return "Escalated to a team lead. No reply was sent."

    subject = "Your support request" + (f" - order {ticket['order_id']}" if ticket["order_id"] else "")
    delivery = gmail_tool.send_email(ticket["customer_email"], subject, text)      # raises MailError if it fails
    decision = "edited" if text.strip() != (ticket["draft"] or "").strip() else "approved"
    db.run("""UPDATE tickets SET status = 'sent', decision = :decision, final_reply = :text, delivery = :delivery,
              handled_by = :staff, completed_at = now() WHERE id = :id AND status = 'pending'""",
           decision=decision, text=text, delivery=delivery, staff=staff, id=ticket["id"])
    return delivery


def dashboard():
    """Work counts. 'Past week' = the last 7 days including today."""
    return db.run(f"""
        WITH day AS (SELECT date_trunc('day', now() AT TIME ZONE '{TIMEZONE}') AT TIME ZONE '{TIMEZONE}' AS today)
        SELECT
            count(*) FILTER (WHERE completed_at >= day.today)                                         AS done_today,
            count(*) FILTER (WHERE completed_at >= day.today - interval '1 day' AND completed_at < day.today) AS done_yesterday,
            count(*) FILTER (WHERE completed_at >= day.today - interval '6 days')                     AS done_week,
            count(*) FILTER (WHERE status = 'pending' AND created_at >= day.today)                    AS pending_today,
            count(*) FILTER (WHERE status = 'pending')                                                AS pending_all
        FROM tickets, day
    """)[0]


def done_per_day():
    """Tickets completed on each of the last 7 days (for the chart)."""
    return db.run(f"""
        SELECT to_char(d, 'YYYY-MM-DD') AS day,
               (SELECT count(*) FROM tickets
                WHERE (completed_at AT TIME ZONE '{TIMEZONE}')::date = d::date) AS completed
        FROM generate_series((now() AT TIME ZONE '{TIMEZONE}')::date - 6, (now() AT TIME ZONE '{TIMEZONE}')::date, interval '1 day') AS d
        ORDER BY d
    """)


def for_customer(email:str, limit:int = 30):
    """This customer's own requests (chat messages that needed an e-mail reply), newest first.
    Only what the customer may see: no risk reasons, drafts or staff names."""
    return db.run("""
        SELECT id, created_at, completed_at, order_id, summary, ticket, status, final_reply
        FROM tickets WHERE lower(customer_email) = lower(:email)
        ORDER BY created_at DESC LIMIT :limit
    """, email=email.strip(), limit=limit)


def history(status:str = "all", limit:int = 50):
    """All tickets, newest first. status: "all", "pending", "sent" or "escalated"."""
    return db.run("""
        SELECT id, thread_id, created_at, completed_at, customer_email, order_id, category, urgency, summary, ticket,
               risk_reasons, draft, final_reply, status, decision, delivery, handled_by
        FROM tickets WHERE (:status = 'all' OR status = :status)
        ORDER BY created_at DESC LIMIT :limit
    """, status=status, limit=limit)


