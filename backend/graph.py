"""
This is where we are going to build our langgraph state for the customer support agent workflow.

Overview of the process we will build:

START -> guard -> END                                              (blocked: spam, too long, prompt injection)
START -> guard -> route -> chat reply -> END                       (unimportant: answered straight in the chatbox)
START -> guard -> route -> triage -> lookup -> policy -> draft -> risk check ----> send -> END
START -> guard -> route -> triage -> lookup -> policy -> draft -> risk check ----> human review -> send -> END
START -> guard -> route -> triage -> lookup -> policy -> draft -> risk check ----> human review -> escalate -> END

guard (harness.check_input): blocks bad input before any AI call, and hides passwords, IC/card/passport numbers,
e-mail addresses and phone numbers, so the AI only sees the cleaned message.

route: a customer chat message is either "chat" (greetings, how-to, general product questions) or
"email" (an issue, complaint, refund, policy or legal question that needs a formal reply).
Tickets typed in by staff in the helpdesk are always "email".

risk check, new policy: if the draft only acknowledges the request (no decision or outcome), it can be sent
automatically. The old hard rules still apply: a refund above the agent limit, a refund without a matching
order, or anything legal always needs a person. So does any problem harness.check_output finds in the draft
(made-up RM amounts or tracking numbers, refund promises the rules do not allow, links, contact details, ...).
"""

import os
import uuid
import operator
from dotenv import load_dotenv
from typing import Annotated, Literal, TypedDict
from langchain.chat_models import init_chat_model
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from . import tools
from . import tracing
from . import gmail_tool
from . import product_chat
from . import harness
from . import redaction

load_dotenv()

REFUND_LIMIT_RM = 100

NODE_TITLES = {
    "guard" : "Check the message", "route" : "Chat or e-mail?", "chat_reply" : "Reply in the chat",
    "triage" : "Triage the ticket", "lookup" : "Look up the order", "policy": "Find the policy",
    "draft" : "Draft a reply", "risk_check" : "Check the risk", "human_review": "Human review",
    "send" : "Send the reply", "escalate" : "Escalate to team lead",
}
def get_llm():
    return init_chat_model(
        model=os.environ["LLM_MODEL"],
        model_provider=os.environ.get("LLM_PROVIDER"),
    )

class SupportState(TypedDict, total=False):
    ticket: str
    customer_email: str
    source: str                 # "chat" (customer chatbox) or "helpdesk" (typed in by staff)
    chat_history: list          # earlier chat messages, for the chat reply
    channel: str                # "blocked" (by guard), "chat" or "email" (decided by route)
    input_review: list          # harness warnings about the message (for example a link): a person must check
    orders: list                # this customer's orders: their order and tracking numbers are swapped for
                                # ORDER_1 / TRACKING_1 before the AI sees them, and swapped back in its replies
    foreign_order: bool         # the message names an order number that is not one of this customer's
    chat_reply: str
    acknowledgement_only: bool
    category: str
    urgency: str
    sentiment: str
    summary: str
    refund_requested: bool
    order_id: str
    order: dict
    risk_reasons: list[str]
    need_human: bool
    decision: str
    final_reply: str
    policy:str
    draft:str
    delivery:str
    log: Annotated[list[str], operator.add]

class Triage(BaseModel):
    category: Literal["shipping", "refund", "product_issue", "account", "legal", "other"]
    urgency: Literal["low", "medium", "high"]
    sentiment: Literal["positive", "neutral", "negative", "angry"]
    order_id : str | None = Field(default=None, description="The order number such as RG-1003 if the customer wrote one, otherwise null.")
    refund_requested: bool = Field(description="True only if the customer asks for money back")
    summary: str = Field(description="One short sentence: What customer wants")

BLOCKED_REPLY = "Sorry, I can't process this message. Please write your question again in your own words."

def for_model(text: str, state: SupportState) -> str:
    """What the AI may see: the customer's order and tracking numbers become ORDER_1 / TRACKING_1, other
    order or tracking numbers become [order number] / [tracking number]."""
    return redaction.hide_numbers(text or "", state.get("orders") or [])

def from_model(text: str, state: SupportState) -> str:
    """Put the real order and tracking numbers back into what the AI wrote."""
    return redaction.show_numbers(text or "", state.get("orders") or [])

def guard(state:SupportState):
    """Harness input check, before any AI call."""
    orders = tools.orders_for_email(state["customer_email"])
    result = harness.check_input(state["ticket"])
    # hide e-mail addresses, phone numbers, long numbers, names (including the customer's own) and addresses
    clean = redaction.redact(result["text"], redaction.names_of(orders))
    own = {order["order_id"].upper() for order in orders}
    foreign = any(number.upper() not in own for number in redaction.ORDER_NUMBER.findall(clean))
    if result["blocked"]:
        return {"ticket": clean, "channel": "blocked", "chat_reply": result["blocked"],
                "log": ["Input check: " + result["blocked"]]}
    if result["stop"]:
        return {"ticket": clean, "channel": "blocked", "chat_reply": BLOCKED_REPLY,
                "log": ["Input check: " + "; ".join(result["stop"])]}
    note = "personal details hidden before the AI" if clean != state["ticket"].strip() else "nothing to hide"
    return {"ticket": clean, "input_review": result["review"], "orders": orders, "foreign_order": foreign,
            "log": [f"Input check passed ({note})."]}

def after_guard(state:SupportState):
    return END if state.get("channel") == "blocked" else "route"

class Route(BaseModel):
    channel: Literal["chat", "email"] = Field(description=(
        "chat = unimportant: greetings, thanks, how to set up or use a product, general product questions, "
        "where an order is. email = needs a formal reply: a problem or complaint (for example a parcel not "
        "received even though it shows delivered), damaged or faulty item, refund or return, policy question, "
        "account problem, or anything legal."))

def route(state:SupportState):
    if state.get("source") != "chat":
        return {"channel": "email", "log": ["Helpdesk ticket: handled by e-mail."]}
    try:
        result = get_llm().with_structured_output(Route).invoke(
            "Decide how to answer this message from a customer of an online electronics shop.\n"
            "The message can be in any language (English, Bahasa Melayu, ...): decide by its meaning, not its language.\n"
            "Examples: 'Bila pesanan saya akan sampai?' (when will my order arrive) = chat; "
            "'Bagaimana nak guna produk ini?' (how do I use this) = chat; "
            "'Barang saya rosak, saya mahu bayaran balik' (my item is broken, I want a refund) = email.\n\n"
            f"Message:\n{for_model(state['ticket'], state)}")
        channel = result.channel
    except Exception as err:
        return {"channel": "email", "log": [f"Could not decide ({type(err).__name__}); handled by e-mail to be safe."]}
    return {"channel": channel, "log": ["Simple question: answered in the chat." if channel == "chat"
                                        else "Needs a formal reply: handled by e-mail."]}

def chat_reply(state:SupportState):
    orders = state.get("orders") or []
    names = redaction.names_of(orders)
    history = [{"role": m["role"], "content": redaction.redact(harness.sanitize(m["content"]), names)}   # cleaned too
               for m in state.get("chat_history") or []]
    reply = product_chat.answer(history, state["ticket"], orders)    # hides and shows the numbers itself
    return {"chat_reply": reply, "log": ["Replied in the chat."]}

def after_route(state:SupportState):
    return "chat_reply" if state["channel"] == "chat" else "triage"

def triage(state:SupportState):
    try:
        result = get_llm().with_structured_output(Triage).invoke(
            "You will triage customer-support ticket for an online electronics shop. Classify this ticket.\n\n"
            f"Ticket: \n{for_model(state['ticket'], state)}"
        )
        info = result.model_dump()
        # The AI saw ORDER_1 etc.: turn it back into the real order number (anything else is not an order of theirs)
        number = from_model(info.get("order_id") or "", state)
        info["order_id"] = number if redaction.ORDER_NUMBER.fullmatch(number) else None
    except Exception as err:
        info = {"category":"other", "urgency":"medium", "sentiment":"neutral", "order_id":None,
                 "refund_requested": False, "summary":"(Triage failed, a person must read this ticket)"}
        return {**info, "log": [f"Triage failed ({type(err).__name__}); sent to a person."]}
    return {**info, "log":[f"Category {info['category']}, urgency {info['urgency']}, sentiment {info['sentiment']}."]}

def lookup(state: SupportState):
    if state.get("foreign_order") and not state.get("order_id"):
        # They named an order number that is not theirs: do not guess another order
        return {"order": None, "log": ["The message names an order number that is not one of this customer's orders."]}
    order = tools.find_order(state.get("order_id"), state.get("customer_email"))
    return {"order":order, "log": [tools.describe_order(order)]}

def policy(state: SupportState):
    text = tools.search_policy(state['category'], state['ticket'])
    return {"policy": text, "log": ["Policy found. " if text else "No policy text matches this ticket."]}

def greeting_for(state: SupportState):
    # Customer chat: the privacy notice promises their name is not sent to the AI, so no name in the prompt
    if state.get("source") == "chat":
        return "Hi there,"
    return tools.greeting(state.get("order"))

def draft(state: SupportState):
    reply = get_llm().invoke(for_model(
        "You are a polite support agent for Riverside Gadgets, and online shop in Malaysia (prices always in RM).\n"
        "Write a reply e-mail of 80-120 words. Rules: \n"
        " -Use ONLY the order facts and the policy below. Never invent facts, dates, tracking number or promises. \n"
        " -Order and tracking numbers are shown as ORDER_1, TRACKING_1 and so on: write them exactly like that. \n"
        " -You may approve a refund ONLY IF the policy allow it for the amount and the order is still inside the return window. \n"
        " -Do not ask for anything that the ticket or the order facts already contain. Ask only for the missing info needed. \n"
        " -If the ticket mentions a lawyer, legal action or a chargeback, DO NOT argue and DO NOT promises anything: Say a team will contact them for assisstance. \n"
        " -If it is a complaint the order facts cannot settle (for example a parcel marked delivered that never arrived, or an order "
        "that is late), write ONLY an acknowledgement: say sorry, confirm you received the report, and say the support team will "
        "look into it and reply by e-mail. Do NOT ask the customer to do checks, and do NOT mention or decide refunds, "
        "replacements or compensation. \n"
        f"- Start the e-mail with exactly: {greeting_for(state)} \n"
        " -Sign off 'Riverside Gadgets Support'. \n\n"
        f"Ticket:\n{state['ticket']}\n\n What the customer wants: {state['summary']}\n\n"
        f"Order facts: \n{tools.describe_order(state.get('order'))}\n\nPolicy:\n{state['policy'] or '(none)'}", state)
    )
    return {"draft": from_model(reply.content.strip(), state), "log":["Reply drafted."]}

class AcknowledgementCheck(BaseModel):
    acknowledgement_only: bool = Field(description=(
        "True only if the e-mail just confirms the request was received and will be looked into, WITHOUT any "
        "decision or outcome: no refund, replacement, return or compensation approved or refused, no blame, "
        "no promise of a result."))

def is_acknowledgement_only(draft_text: str):
    try:
        result = get_llm().with_structured_output(AcknowledgementCheck).invoke(
            "Read this customer-support e-mail draft and answer the question.\n\n"
            f"Draft:\n{draft_text}")
        return result.acknowledgement_only
    except Exception:
        return False                              # if unsure, a person checks it

def risk_check(state: SupportState):
    hard=[]        # former policy: these ALWAYS need a person
    soft=[]        # these can be skipped when the draft is only an acknowledgement
    text = state['ticket'].lower()
    order = state.get('order')
    if any(word in text for word in tools.LEGAL_WORDS):
        hard.append("Legal or chargeback threat")
    if state['refund_requested'] and order is None:
        hard.append("Refund requested but no matching order.")
    if state['refund_requested'] and order and order['amount_rm'] > REFUND_LIMIT_RM:
        hard.append(f"Refund of RM{order['amount_rm']:.2f} is above the RM {REFUND_LIMIT_RM} agent limit")
    if state['sentiment'] == "angry":
        soft.append("Angry customer")
    if state['urgency'] == "high":
        soft.append("High urgency")
    if not state['policy']:
        soft.append("Non policy text found for this question")
    hard += state.get("input_review") or []                      # harness: for example a link in the message
    if state.get("foreign_order"):
        hard.append("The message names an order number that is not this customer's")
    problems = harness.check_output({"draft": state['draft'], "order": order, "policy": state.get('policy') or "",
                                     "request": state['ticket'], "refund_requested": state['refund_requested']},
                                    REFUND_LIMIT_RM)
    hard += [f"Draft check: {problem}" for problem in problems]  # harness: problems in the AI's draft
    reasons = hard + soft

    if not reasons:
        return {"risk_reasons": [], "need_human": False, "acknowledgement_only": False,
                "log": ["No risk found: the reply can go out automatically."]}
    if not hard and is_acknowledgement_only(for_model(state['draft'], state)):
        return {"risk_reasons": soft, "need_human": False, "acknowledgement_only": True,
                "log": ["Only an acknowledgement (no decision in it): sent automatically despite: " + "; ".join(soft)]}
    return {"risk_reasons": reasons, "need_human": True, "acknowledgement_only": False,
            "log": ["Human review needed: " + "; ".join(reasons)]}

def human_review(state: SupportState):
    answer = interrupt({"ticket": state['ticket'], "draft": state['draft'], "reason": state['risk_reasons']})
    if answer['action']=="reject":
        return {"decision":"rejected", "log": [f"Person incharge rejected the draft. Note: {answer.get('note') or '-'}"]}
    text = (answer.get("text") or state['draft']).strip()
    edited = text != state['draft'].strip()
    return {"decision": "edited" if edited else "approved", "final_reply":text,
            "log": ["Person edited the reply." if edited else "Person approved the reply."]}

def send(state: SupportState):
    reply = state.get("final_reply") or state['draft']
    order = state.get("order")
    subject = "Your support request" + (f" - order {order['order_id']}" if order else "")
    delivery = gmail_tool.send_email(state['customer_email'], subject, reply)
    return {"final_reply": reply, "decision": state.get('decision') or "auto",
            "delivery":delivery ,"log": [delivery]}

def escalate(state: SupportState):
    return {"final_reply": "", "log": ["Case escalated to a team lead. No reply was sent."]}

def after_risk_check(state: SupportState):
    return "human_review" if state['need_human'] else "send"

def after_review(state= SupportState):
    return "escalate" if state['decision']=="rejected" else "send"

def build_graph():
    builder = StateGraph(SupportState)
    for name, function in [("guard", guard), ("route", route), ("chat_reply", chat_reply),
                           ("triage", triage), ("lookup", lookup), ("policy", policy), ("draft", draft),
                           ("risk_check", risk_check), ("human_review", human_review), ("send", send), ("escalate", escalate)]:
        builder.add_node(name, function)
    builder.add_edge(START, "guard")
    builder.add_conditional_edges("guard", after_guard, ["route", END])
    builder.add_conditional_edges("route", after_route, ["chat_reply", "triage"])
    builder.add_edge("chat_reply", END)
    builder.add_edge("triage", "lookup")
    builder.add_edge("lookup", "policy")
    builder.add_edge("policy", "draft")
    builder.add_edge("draft", "risk_check")
    builder.add_conditional_edges("risk_check", after_risk_check, ["human_review", "send"])
    builder.add_conditional_edges("human_review", after_review, ["send", "escalate"])
    builder.add_edge("send", END)
    builder.add_edge("escalate", END)
    return builder.compile(checkpointer=InMemorySaver()) #the bot will wait for the human_review

def new_thread_id():
    return uuid.uuid4().hex

def _config(thread_id:str):
    return {"configurable" : {"thread_id":thread_id}}

def start_case(graph, thread_id:str, ticket:str, email:str, source:str="helpdesk", chat_history=None):
    yield from tracing.stream_traced(graph, {"ticket": ticket, "customer_email": email, "source": source,
                                             "chat_history": chat_history or [], "log": []},
                                     _config(thread_id), session_id=thread_id, user_id=email)

def run_case(graph, thread_id:str, ticket:str, email:str, source:str="chat", chat_history=None):
    """Run the agent through the harness: one retry for temporary AI errors, and time/token counts.
    Returns the stats from harness.run (seconds, retries, input_tokens, output_tokens, models)."""
    start = {"ticket": ticket, "customer_email": email, "source": source,
             "chat_history": chat_history or [], "log": []}
    return tracing.run_traced(lambda config: harness.run(graph, config, start), _config(thread_id),
                              session_id=thread_id, user_id=email)

def resume_case(graph, thread_id:str, answer:dict):
    email = graph.get_state(_config(thread_id)).values.get("customer_email")
    yield from tracing.stream_traced(graph, Command(resume=answer), _config(thread_id),
                                     session_id=thread_id, user_id=email)

def case_state(graph, thread_id:str):
    return graph.get_state(_config(thread_id)).values

def pending_review(graph, thread_id:str):
    for task in graph.get_state(_config(thread_id)).tasks:
        if task.interrupts:
            return task.interrupts[0].value
    return None