# Architecture

Design, workflow and logic of the Riverside Gadgets support desk. Back to the [README](../README.md).

## 1. Architecture diagram

```mermaid
flowchart LR
    B["Browser<br/>(customer or staff)"] -- "HTTPS (localhost only)" --> F["Frontend<br/>Streamlit: frontend/app.py + screens/"]
    F --> BE["Backend (Python)<br/>backend/: LangGraph agent, harness,<br/>login, tickets"]
    BE -- "SQLAlchemy + psycopg" --> DB[("PostgreSQL 18<br/>accounts, codes, consents,<br/>access log, tickets")]
    BE -- "cleaned text only<br/>(LangChain, HTTPS)" --> M["Model provider<br/>OpenAI API: gpt-6-luna"]
    BE -- "SMTP over TLS" --> E["E-mail service<br/>Gmail"]
    BE -. "optional traces" .-> L["Langfuse"]
    BE --> O["backend/data/<br/>orders.json, knowledge_base.md"]
```

- The frontend and backend run in **one Python process** (Streamlit runs the backend code directly); the split is by folder:
  `frontend/` only draws screens, `backend/` has no screens.
- The app listens on `127.0.0.1` only and serves HTTPS with a local certificate (`.streamlit/config.toml`).
- The shop's orders and policy are files (`backend/data/`); a real shop would read them from its order system.

## 2. Folder guide

| Path | What it does |
|---|---|
| `frontend/app.py` | Entry point. Checks idle time, reads the account's role, shows the login screens, the customer portal or the helpdesk |
| `frontend/screens/login.py` | Log in, Create account (with the privacy notice), Forgot password, 6-digit code, new password |
| `frontend/screens/customer.py` | Customer portal: privacy notice, My orders, My requests, Product chat, Privacy (consent) |
| `frontend/screens/helpdesk.py` | Staff helpdesk: Pending approval, Dashboard, Ticket history |
| `frontend/screens/common.py` | Shared: the one agent (`get_graph`), log in, log out, codes |
| `backend/graph.py` | The LangGraph agent: every step and branch (section 3) |
| `backend/harness.py` | Input checks, output checks, retries, token and cost counting (section 5) |
| `backend/redaction.py` | Hides personal data (e-mail, IC, card, phone, passport, long numbers, names, addresses) and swaps order/tracking numbers for placeholders and back |
| `backend/product_chat.py` | Prompt and rules for replies in the chat (products the customer bought only) |
| `backend/tools.py` | Order lookup (own orders only) and policy search |
| `backend/db.py` | PostgreSQL: accounts, roles, passwords, login codes and limits, notices, consents, access log |
| `backend/portal.py` | Login and customer-portal logic (privacy notice text, codes, passwords) |
| `backend/tickets.py` | Saves tickets, pending list, finishing tickets, dashboard counts, customer requests |
| `backend/gmail_tool.py` | Sends e-mail through Gmail (one recipient only) |
| `backend/tracing.py` | Optional Langfuse tracing |
| `backend/setup_database.py` | Creates or upgrades the tables; makes an account staff |
| `backend/seed.py` | Test customer and staff accounts |
| `backend/make_certificate.py` | Local HTTPS certificate |
| `backend/database/schema.sql`, `grants.sql` | Tables, and the limited rights of the app's database user |
| `evaluation/` | Test questions and the runner for the real-model evaluation |
| `docs/` | This file, the evaluation report, screenshots |

## 3. Agent workflow (LangGraph)

```mermaid
flowchart TD
    S([START: customer chat message]) --> G["guard<br/>harness.check_input<br/>hide personal data"]
    G -->|"blocked: too short, too long,<br/>spam, prompt injection"| X([END: 'please rephrase'<br/>no model call])
    G --> R{"route<br/>(model)"}
    R -->|chat| C["chat_reply<br/>(model, own orders + policy)"] --> E1([END: answer in the chatbox])
    R -->|email| T["triage<br/>(model: category, urgency,<br/>sentiment, order, refund?)"]
    T --> LK["lookup<br/>(own orders only)"] --> P["policy<br/>(search knowledge base)"] --> D["draft<br/>(model: e-mail reply)"]
    D --> K{"risk_check<br/>rules + harness.check_output<br/>+ acknowledgement check (model)"}
    K -->|no risk, or acknowledgement only| SE["send<br/>(Gmail)"] --> E2([END: e-mailed, customer told in chat])
    K -->|a person must decide| H["human_review<br/>(pause: staff Pending approval)"]
    H -->|approve or edit| SE
    H -->|reject| ES["escalate"] --> E3([END: team lead, no reply sent])
```

The agent keeps its state in memory (`InMemorySaver`), so it can pause at `human_review` and continue when staff decide.
Every finished or paused run is also saved in the `tickets` table, so staff can still finish a ticket after a restart
(the reply is then sent straight from the saved ticket).

## 4. Decision logic

| Situation | What the agent does |
|---|---|
| Message too short (under 5 characters, except greetings such as "hi"), over 2,000 characters, spam, or prompt injection | **Blocked** before any model call; the customer is asked to rephrase |
| Greeting, thanks, how-to, general product question, order status | **Replies in the chat** (no ticket, no e-mail) |
| Needs a formal reply and no risk rule is hit (for example a small refund the policy allows) | **Sends the e-mail** automatically |
| Angry, high urgency or no matching policy text, **and** the draft is **only an acknowledgement** (no decision) and passes the draft checks | **Sends the acknowledgement** automatically |
| Refund above RM 100, refund without a matching order, an order number that is not the customer's, legal words (lawyer, chargeback, tribunal, police, sue), a link in the message, or any draft-check problem | **Waits for staff** in Pending approval |
| Angry, high urgency or no policy text, and the draft contains a decision | **Waits for staff** |
| Staff approve or edit | Sends the (edited) reply |
| Staff reject | Escalates to a team lead; no reply is sent |

## 5. Harness

`backend/harness.py`, connected in `backend/graph.py`.

| Part | What it does |
|---|---|
| Input checks (`check_input`, step `guard`) | Length 5–2,000 characters (short greetings allowed); must contain words; no long repeated characters; removes hidden characters and HTML; detects prompt injection in English, Bahasa Melayu and Chinese (ignore/override instructions, "you are now", developer mode, fake system/assistant turns, attempts to set internal fields); flags links for staff |
| Hiding personal data | Passwords, PINs, OTPs (`sanitize`); e-mail addresses, IC, card, phone and passport numbers and other long numbers; names (the customer's own name from their orders, "my name is…", "I'm…", titles such as Encik/Puan/Dr, bin/binti names) and addresses (Jalan/Taman/Lorong…, postcodes, "… Road") (`redaction.redact`) are replaced before the text reaches the model, the ticket or the chat history sent to the model |
| Hiding order and tracking numbers | Before every model call the customer's own order and tracking numbers become `ORDER_1`, `TRACKING_1`… and any other order or tracking number becomes `[order number]` / `[tracking number]` (`redaction.hide_numbers`). The real numbers are put back into the model's reply and triage result (`show_numbers`). An order number that is not the customer's always goes to staff, and no other order is guessed |
| Output checks (`check_output`, in `risk_check`) | Draft length 5–200 words; sign-off present; no links, e-mail addresses or phone numbers; no RM amount or tracking number that is not in the order or policy; no guarantee, voucher, discount or compensation the policy does not mention; no refund promise the rules do not allow; flags a refund request the model did not report; no "as an AI"/instructions talk. Any problem sends the ticket to staff |
| Retries (`run`) | Up to 2 attempts; a retry happens only for temporary errors (timeout, rate limit, connection, server unavailable) and continues from the last saved step |
| Counting (`run`, `cost`) | Time, input and output tokens per model, and cost from the prices in `.env` |
| Other limits | Chat message max 1,000 characters; 30 chat questions per visit; the model remembers the last 10 chat messages |

## 6. Data

| Table | Holds | Personal data |
|---|---|---|
| `accounts` | E-mail fingerprint, password hash, role (`NULL` customer, `'emp'` staff), times | Fingerprint only: HMAC-SHA256 with the secret `EMAIL_HASH_KEY`. Password: scrypt with a random salt |
| `challenges` | 6-digit codes: fingerprint, code hash, tries, expiry | Code stored as a keyed hash |
| `notices` | Exact privacy notice text per version | None |
| `acknowledgements`, `consents` | Who confirmed which notice version, and consent for the AI chat (with withdrawal time) | Fingerprint |
| `access_log` | Logins, wrong passwords, codes, resets, chat messages sent (not their text) | Fingerprint |
| `tickets` | Chat messages that needed an e-mail reply: cleaned message, order, triage, draft, reply, status, staff | **Customer e-mail in plain text** (needed to reply) and the cleaned message |

- **Encrypted:** everything between browser and app (HTTPS), between app and OpenAI (HTTPS) and app and Gmail (TLS).
  E-mails in `accounts`, passwords and codes are **hashed**, not encrypted. The database itself is **not** encrypted at rest.
- **Not stored:** passwords, IC/card/passport numbers, names, and chat messages answered in the chat.
- **Keeping period:** not automated yet. Tickets keep the customer's e-mail, so the shop should delete tickets after its
  keeping period (for example 12 months) and old access-log rows. This is listed as an improvement below.

## 7. Security and privacy

- **Sign-in:** e-mail and password; new accounts and password resets need a 6-digit code e-mailed to the address.
  Limits: 3 wrong passwords per minute, 5 in 15 minutes locks the account for 15 minutes, 3 codes per 15 minutes,
  3 password resets per 24 hours, sign-up codes valid 10 minutes, reset codes and the new-password page valid
  `RESET_EXPIRY_MINUTES` (30). Log out clears the whole session; 30 minutes without activity logs out.
- **Roles:** everyone who signs up is a customer. Only the database admin can make someone staff
  (`python -m backend.setup_database --make-staff`). The limited app user in `grants.sql` cannot set roles.
  The role is read from the database on every page load.
- **Own data only:** customers see only orders and requests of their own verified e-mail; the agent's order
  lookup never returns another customer's order, even if its number is typed.
- **Hidden from the model:** see section 5. For customer chats the e-mail greeting is "Hi there" (no name);
  order facts sent to the model contain no name or e-mail, and order and tracking numbers appear only as
  `ORDER_1` / `TRACKING_1`. The evaluation checks every prompt for this.
- **PDPA (Malaysia, 2010, amended 2024) points:** privacy notice in Bahasa Melayu and English before sign-up and
  before using the customer portal, with versions stored; separate consent for the AI chat that can be withdrawn
  at any time; only the data needed is collected; the notice says the AI service may be outside Malaysia;
  access log for security; staff-only access to tickets. Still for the shop to do: keeping periods, a breach
  plan, and checking the model and e-mail providers' data terms.

## 8. Design choices

| Choice | Why |
|---|---|
| LangGraph with explicit steps | Each decision (route, risk check, human review) is a visible step that can be tested, traced and explained |
| Rules for safety, the model for language | Refund limits, legal words and the harness are plain code, so they give the same answer every time; the model only classifies and writes |
| Human review as a pause in the graph | Staff decide in the Pending approval tab and the same run continues; nothing risky is sent without them |
| Acknowledgement-only auto-send | Customers get a fast answer for complaints that need investigating, without the agent deciding anything |
| One Streamlit app with roles | One login screen for customers and staff, as required; less code than a separate frontend and API |
| E-mail fingerprints instead of e-mails | A database leak does not reveal who the customers are (except in tickets, which need the address) |
| Harness before and after the model | Stops injection and personal data before any token is spent, and catches made-up facts before anything is sent |

**What I would improve next:** automatic deletion after a keeping period; encrypt the customer e-mail in `tickets`;
a persistent LangGraph checkpointer (PostgreSQL) instead of memory; product-name matching in order lookup;
run each evaluation question several times; a real order system instead of `orders.json`; a trusted certificate
for public use; a separate API (FastAPI) if a mobile app or other channels are added.
