# Riverside Gadgets support desk

An AI customer-support desk for a small online electronics shop in Malaysia. Customers chat with an AI agent about
the products they bought; simple questions are answered in the chat, problems are answered by e-mail, and anything
risky waits for a staff member to approve. Built with LangGraph, LangChain, Streamlit and PostgreSQL.

| | |
|---|---|
| Architecture, workflow, decision logic, harness, data, security | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Evaluation (real model, accuracy, cost per run) | [docs/EVAL_REPORT.md](docs/EVAL_REPORT.md) |
| Setup | [Setup](#setup) |
| Seed users | [Seed users](#seed-users) |
| Model declaration | [Model declaration](#model-declaration) |
| Licence | [MIT](LICENSE) |

## Screenshots

| Log in | Customer | Staff |
|---|---|---|
| ![Log in page](docs/screenshots/login.png) | ![Customer screen with a chat reply](docs/screenshots/customer.png) | ![Staff screen with a case waiting for approval](docs/screenshots/staff.png) |

Test data only.

## Objective

**Problem:** a small shop gets the same questions again and again ("where is my parcel?", "how do I set this up?")
mixed with complaints and refund requests that need care. Answering everything by hand is slow; letting an AI answer
everything is risky (wrong refunds, made-up facts, legal trouble, personal data sent to the AI).

**Users:** the shop's **customers** (ask questions, follow their requests) and **staff** (approve risky replies,
follow the work).

**A good result:** simple questions answered instantly; complaints acknowledged quickly; every refund above the
agent's limit, every legal threat and every doubtful draft checked by a person; prompt injection blocked; no personal
data sent to the model; and a very low cost per request.

## Functions

**Customers** (role `NULL`)
- Create an account (e-mail, password, 6-digit e-mail code), log in, reset a forgotten password (code, then new password)
- Read the privacy notice (Bahasa Melayu and English) and give or withdraw consent for the AI chat
- See their own orders
- Chat about the products they bought: simple questions answered in the chat, problems answered by e-mail
- Follow their requests (chat messages that needed an e-mail reply) and read the reply in **My requests**

**Staff** (role `'emp'`)
- Same login screen; after login they see the helpdesk
- **Pending approval:** read why a person must decide, edit the AI's draft, approve and send, or reject and escalate
- **Dashboard:** tickets completed today, yesterday and in the past 7 days, pending today, and a chart per day
- **Ticket history:** every ticket with the customer's message, the reply and who handled it

## Limits

- Orders and the policy are files (`backend/data/`), not a real order system; there is no payment or refund processing.
- Only products bought from the shop; the chat refuses other topics. Replies are in English or Bahasa Melayu.
- The AI can make mistakes; refunds above RM 100 and legal matters always need staff.
- Runs on one computer (`127.0.0.1`) with a self-made certificate; not set up for public hosting.
- Paused cases live in memory: after a restart staff can still finish them from the saved ticket, without tracing.
- No automatic deletion after a keeping period yet; no staff accounts management screen (staff are set in the database).
- Personal-data hiding finds common patterns (IC, card, passport, phone, e-mail, "my name is", titles, bin/binti,
  Jalan/Taman addresses, postcodes) and the customer's own name; a name or address written in an unusual way can still get through.

## Tech stack

| Tool | Version | Used for |
|---|---|---|
| Python | 3.13.18 | Everything |
| Streamlit | 1.67.0 | Web interface (frontend) |
| LangGraph | 1.2.20 | The agent workflow, human-review pause |
| LangChain | 1.3.18 | `init_chat_model`, structured output |
| langchain-core | 1.7.7 | Messages, callbacks, token counting |
| langchain-openai | 1.7.4 | OpenAI model connector |
| openai | 2.54.0 | OpenAI API client |
| Model | OpenAI `gpt-6-luna` | Routing, triage, replies, acknowledgement check |
| PostgreSQL | 18.6 | Database |
| SQLAlchemy | 2.0.57 | Database access |
| psycopg (+ psycopg-binary) | 3.3.8 | PostgreSQL driver |
| Pydantic | 2.13.5 | Structured model output |
| python-dotenv | 1.2.4 | Settings from `.env` |
| pandas | 2.3.3 | Tables and charts |
| cryptography | 50.0.2 | Local HTTPS certificate |
| hashlib / hmac / secrets (Python standard library) | 3.13.18 | Password hashing (scrypt), e-mail fingerprints (HMAC-SHA256), codes |
| smtplib / ssl (Python standard library) | 3.13.18 | Sending e-mail through Gmail |
| Langfuse (optional) | 3.15.0 | Tracing agent runs |

## Setup

### Install first

- **Python 3.13** ([python.org](https://www.python.org/downloads/)), with "Add to PATH" ticked
- **PostgreSQL 18** ([postgresql.org](https://www.postgresql.org/download/)); remember the `postgres` password you choose
- An **OpenAI API key** and a **Gmail account with an App Password** (for e-mail codes and replies)

All commands below are run from the repository root, in PowerShell (Windows) or a terminal.

### 1. Install the packages

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\Activate.ps1
```

```powershell
pip install -r requirements.txt
```

(On macOS or Linux, activate with `source .venv/bin/activate`.)

### 2. Settings

```powershell
copy .env.example .env
```

Open `.env` and fill in the empty values. Every variable is explained in [.env.example](.env.example).

- `EMAIL_HASH_KEY`: make a random secret and paste it in (never change it later):

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

- `OPENAI_API_KEY`: create one at platform.openai.com, "API keys".
- `GMAIL_APP_PASSWORD`: Google Account, Security, 2-Step Verification, App passwords (not your normal password).
- `DATABASE_URL`: `postgresql+psycopg://postgres:<your postgres password>@localhost:5432/riverside`
- Leave the `LANGFUSE_*` keys empty unless you use Langfuse.

### 3. Database

Create an empty database called `riverside` (in pgAdmin: Databases, Create, Database), or:

```powershell
createdb -U postgres riverside
```

Then create the tables:

```powershell
python -m backend.setup_database
```

### 4. Certificate (HTTPS)

```powershell
python -m backend.make_certificate
```

### 5. Seed users

```powershell
python -m backend.seed
```

### 6. Start

```powershell
streamlit run frontend/app.py
```

Open **https://localhost:8501**. The certificate is self-made, so the browser warns the first time:
click **Advanced**, then **Continue**. Log in with a [seed user](#seed-users).

### 7. Evaluation (optional, uses the real model, about US$0.01)

```powershell
python -m evaluation.run_eval
```

It writes [docs/EVAL_REPORT.md](docs/EVAL_REPORT.md). Needs `LLM_PRICE_INPUT_USD_PER_1M` and
`LLM_PRICE_OUTPUT_USD_PER_1M` in `.env` for the cost figures.

### Common errors

| Error | Fix |
|---|---|
| `can't open file ... setup_database.py` or `No module named 'backend'` | Run the commands from the repository root, with `python -m ...` as shown |
| `No module named 'streamlit'` (or another package) | Activate the virtual environment (step 1) before running |
| `password authentication failed` / `server closed the connection` | Check the user and password in `DATABASE_URL`; the user must exist in PostgreSQL |
| `relation "notices" does not exist` (or another table) | Run `python -m backend.setup_database` on the database named in `DATABASE_URL` |
| `column "id" does not exist` | An old `tickets` table from an earlier version: run `python -m backend.setup_database` (it renames the old one) |
| `KeyError: 'EMAIL_HASH_KEY'` / `'DATABASE_URL'`, or `int() argument ... NoneType` | A setting is missing in `.env` (step 2) |
| Browser: "Your connection is not private" | Expected with the self-made certificate: Advanced, Continue |
| Streamlit: `FileNotFoundError` for `certs/cert.pem` | Run `python -m backend.make_certificate` (step 4) |
| "Gmail refused the sign-in" | Use a Gmail App Password, not the account password |
| `WinError 10061` (connection refused) | Langfuse keys are set but no Langfuse server is running: empty the `LANGFUSE_*` keys |
| Icon names shown as text (for example `keyboard_double_arrow_left`) | Browser font loading issue: hard refresh (Ctrl+F5) or allow fonts for the site |

## Seed users

`python -m backend.seed` creates these accounts, already verified (no e-mail code needed). Running it twice does no
harm (it resets them to the test password).

| E-mail | Password | Role | Orders |
|---|---|---|---|
| `customer@example.test` | `Customer123!` | customer | RG-1006, RG-1011 |
| `staff@example.test` | `Staff12345!` | staff | – |
| `aisha@example.test`, `daniel@example.test`, `mei@example.test`, `ravi@example.test`, `sara@example.test` | `Customer123!` | customer | two orders each (one for sara) |

> **Warning:** these are test accounts with published passwords, for local testing only. Remove them before any
> real use. `@example.test` addresses cannot receive e-mail, so log in with the password, not a code.

## Model declaration

| Item | Answer |
|---|---|
| Provider and exact model name | OpenAI, `gpt-6-luna` |
| Cloud API or local model | Cloud API |
| Where it is set | `.env`: `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-6-luna`, key in `OPENAI_API_KEY` |
| What it is used for | Up to 5 calls per message: (1) **route**: chat or e-mail; (2) **chat reply** in the chatbox; (3) **triage**: category, urgency, sentiment, order number, refund asked; (4) **draft** the e-mail reply; (5) **acknowledgement check**: is the draft only an acknowledgement (only when a soft risk rule is hit) |
| Settings changed from default | None: default temperature and parameters via LangChain `init_chat_model`; structured output (Pydantic) for route, triage and the acknowledgement check |
| Price per 1M tokens (USD) | Input US$0.10, output US$0.50, checked 1 December 2026 on third-party price trackers (LiteLLM, PricePerToken); confirm on openai.com/api/pricing |
| Why chosen, other models tried | Low price and fast replies for short support tasks; the evaluation shows about US$0.28 per 1,000 requests and 5.9 s per run. Other models tried: none. |
| Data sent to it | The customer's message and the last 10 chat messages **after** cleaning; the customer's own order facts (item, price, status, dates); the shop policy text; the draft (for the acknowledgement check) |
| Hidden first | Passwords, PINs, OTPs, e-mail addresses, IC, card, phone and passport numbers, long numbers, names (including the customer's own) and street addresses in the message and chat history; order and tracking numbers appear only as `ORDER_1` / `TRACKING_1` and are put back afterwards; the customer's name and e-mail are never in the prompts for customer chats. Prompt-injection and spam messages are never sent. Checked in every evaluation prompt: 0 leaks in 31 runs |
| How to switch model | Change `LLM_PROVIDER` and `LLM_MODEL` in `.env` (any provider supported by LangChain `init_chat_model`), add that provider's key and install its package (for example `pip install langchain-anthropic`), then run `python -m evaluation.run_eval` again and update the prices |

## Folder layout

```
README.md, LICENSE, requirements.txt, .env.example, .gitignore
backend/      the agent (graph.py), harness, database, login and ticket logic, data/, database/, setup and seed scripts
frontend/     the Streamlit app (app.py) and its screens
evaluation/   test questions and the evaluation runner
docs/         ARCHITECTURE.md, EVAL_REPORT.md, screenshots/
```

Details for every file: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#2-folder-guide).

## Licence and credits

Released under the [MIT License](LICENSE).

Built with open-source software under their own licences: Streamlit, LangGraph, LangChain, OpenAI Python
(Apache 2.0); SQLAlchemy, Pydantic (MIT); psycopg (LGPL 3); pandas, python-dotenv (BSD); cryptography
(Apache 2.0 / BSD); PostgreSQL (PostgreSQL Licence); Langfuse SDK (MIT). The example orders, customers and policy
are made up. `backend/harness.py` (input and output checks) and `backend/redaction.py` (hiding personal data) are based on code provided by my lecturer for this course, with small changes to connect them to the app.
