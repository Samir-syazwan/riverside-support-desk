-- STEP 2: the tables. Safe to run again.
-- No IC number, no name, no chat messages, no plain passwords (accounts keep only a salted hash). E-mail addresses are kept only as a keyed
-- fingerprint (HMAC). A chat is known by a random reference until the customer verifies an order.

-- one-time codes that prove the person can read the e-mail address on the order
CREATE TABLE IF NOT EXISTS challenges (
    id              text PRIMARY KEY,
    email_hash      text NOT NULL,
    order_id        text,                                -- empty when the details did not match an order
    code_hash       text NOT NULL,
    tries           int NOT NULL DEFAULT 0,
    used            boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS challenges_by_email ON challenges (email_hash, created_at);

-- the exact wording a person saw, saved once per version
CREATE TABLE IF NOT EXISTS notices (
    version         text PRIMARY KEY,
    body            text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- proof that the notice was shown at the first chat and a choice was made
CREATE TABLE IF NOT EXISTS acknowledgements (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_ref     text NOT NULL,                       -- random, one per chat
    email_hash      text,                                -- filled in after the order is verified
    order_id        text,
    notice_version  text NOT NULL REFERENCES notices(version),
    language        text NOT NULL CHECK (language IN ('en', 'ms')),
    recorded_at     timestamptz NOT NULL DEFAULT now()
);

-- consent records (Regulations 2013, reg 3: recorded, maintained, and the business must be able to prove it)
CREATE TABLE IF NOT EXISTS consents (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_ref     text NOT NULL,
    email_hash      text,
    order_id        text,
    purpose         text NOT NULL CHECK (purpose = 'ai_chat'),
    notice_version  text NOT NULL REFERENCES notices(version),
    language        text NOT NULL CHECK (language IN ('en', 'ms')),
    given_at        timestamptz NOT NULL DEFAULT now(),
    withdrawn_at    timestamptz
);

CREATE INDEX IF NOT EXISTS consents_by_session ON consents (session_ref, id);
CREATE INDEX IF NOT EXISTS consents_by_email ON consents (email_hash);

-- who did what, and when: for security checks and for investigating a data breach
CREATE TABLE IF NOT EXISTS access_log (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email_hash      text NOT NULL,
    order_id        text,
    event           text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS log_by_email ON access_log (email_hash, created_at);
-- the app counts wrong passwords and reset requests from access_log (login and reset limits)
CREATE INDEX IF NOT EXISTS log_by_email_event ON access_log (email_hash, event, created_at);

-- customer accounts: made once, after the person proves they own the e-mail on an order.
-- Still no name and no plain e-mail: the account is the e-mail fingerprint plus a salted, slow password hash.
CREATE TABLE IF NOT EXISTS accounts (
    email_hash           text PRIMARY KEY,
    password_hash        text NOT NULL,                -- scrypt with a random salt, never the password itself
    created_at           timestamptz NOT NULL DEFAULT now(),
    password_changed_at  timestamptz NOT NULL DEFAULT now(),
    last_login_at        timestamptz
);

-- who the account belongs to: NULL = customer (customer portal), 'emp' = employee (helpdesk).
-- Everyone who signs up is a customer. Only the database admin can make someone 'emp' (see make_staff.py).
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS role text CHECK (role IN ('emp'));

-- helpdesk tickets: for the staff "Pending approval" tab and the dashboard.
-- The customer's e-mail is kept here (staff must be able to reply). Delete old tickets after your keeping period.
CREATE TABLE IF NOT EXISTS tickets (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    thread_id       text NOT NULL UNIQUE,                 -- the agent run (LangGraph / Langfuse)
    customer_email  text NOT NULL,
    ticket          text NOT NULL,                        -- what the customer wrote
    order_id        text,
    category        text,
    urgency         text,
    sentiment       text,
    summary         text,
    risk_reasons    text[] NOT NULL DEFAULT '{}',
    draft           text,                                 -- the AI's reply draft
    final_reply     text,                                 -- what was sent
    status          text NOT NULL CHECK (status IN ('pending', 'sent', 'escalated')),
    decision        text,                                 -- auto / approved / edited / rejected
    delivery        text,                                 -- what Gmail said
    handled_by      text,                                 -- e-mail fingerprint of the staff member
    created_at      timestamptz NOT NULL DEFAULT now(),
    completed_at    timestamptz                           -- when it was sent or escalated
);
CREATE INDEX IF NOT EXISTS tickets_by_status ON tickets (status, created_at);
CREATE INDEX IF NOT EXISTS tickets_by_completed ON tickets (completed_at);
