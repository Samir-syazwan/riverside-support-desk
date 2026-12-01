-- Run AFTER schema.sql, as the postgres admin.
-- Gives the app's database user only what db.py needs (PDPA: security principle). No DELETE anywhere.
-- If the support_app user does not exist yet, create it first:
--     CREATE ROLE support_app LOGIN PASSWORD '<a strong password>';

GRANT SELECT, INSERT, UPDATE ON challenges       TO support_app;  -- create codes, count tries, mark used
GRANT SELECT, INSERT         ON notices          TO support_app;  -- save each notice version once
GRANT SELECT, INSERT, UPDATE ON acknowledgements TO support_app;  -- update = attach fingerprint after login
GRANT SELECT, INSERT, UPDATE ON consents         TO support_app;  -- update = attach fingerprint, withdraw
GRANT SELECT, INSERT         ON access_log       TO support_app;  -- add to the log and count tries; never change or delete it
-- accounts: the app can create accounts and change passwords, but can NEVER set or change the role,
-- so nobody can make themselves an employee through the app.
REVOKE INSERT, UPDATE ON accounts FROM support_app;
GRANT SELECT ON accounts TO support_app;
GRANT INSERT (email_hash, password_hash) ON accounts TO support_app;
GRANT UPDATE (password_hash, password_changed_at, last_login_at) ON accounts TO support_app;

GRANT SELECT, INSERT, UPDATE ON tickets          TO support_app;  -- helpdesk: save tickets, approve, dashboard

GRANT USAGE ON SEQUENCE acknowledgements_id_seq, consents_id_seq, access_log_id_seq, tickets_id_seq TO support_app;
