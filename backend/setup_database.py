"""
Sets up the PostgreSQL database for app.py. YOU run it; it signs in with the DATABASE_URL in .env.

From the repository root:

    python -m backend.setup_database                           create/upgrade the tables, then show a check
    python -m backend.setup_database --make-staff me@example.test   make that account an employee (helpdesk)
    python -m backend.setup_database --remove-staff me@example.test make that account a customer again

DATABASE_URL must use an admin user (for example postgres) for this script, because it creates tables,
gives rights and changes roles. Safe to run again: existing tables and data are kept.
"""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()
HERE = Path(__file__).parent
engine = create_engine(os.environ["DATABASE_URL"])


def run_file(name):
    sql = (HERE / "database" / name).read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)
    print(f"Ran database/{name}")


def move_old_tickets_table():
    """An older design had a different 'tickets' table (with ticket_id instead of id).
    Rename it so nothing is lost, and so schema.sql can create the new one."""
    with engine.begin() as conn:
        exists = conn.execute(text("SELECT to_regclass('public.tickets') IS NOT NULL")).scalar()
        has_id = conn.execute(text("""SELECT count(*) FROM information_schema.columns
                                      WHERE table_schema = 'public' AND table_name = 'tickets' AND column_name = 'id'""")).scalar()
        if exists and not has_id:
            new_name = "tickets_old_design"
            n = 2
            while conn.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{new_name}"}).scalar():
                new_name = f"tickets_old_design_{n}"
                n += 1
            conn.exec_driver_sql(f'ALTER TABLE tickets RENAME TO "{new_name}"')
            print(f"Found an old 'tickets' table from an earlier design: renamed it to '{new_name}' (data kept).")


def check():
    with engine.connect() as conn:
        user = conn.execute(text("SELECT current_user")).scalar()
        database = conn.execute(text("SELECT current_database()")).scalar()
        tables = [r[0] for r in conn.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' ORDER BY 1"))]
        has_role = conn.execute(text(
            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'accounts' AND column_name = 'role'")).scalar() == 1
        accounts = conn.execute(text("SELECT count(*) FROM accounts")).scalar()
        staff = conn.execute(text("SELECT count(*) FROM accounts WHERE role = 'emp'")).scalar()
        app_user = conn.execute(text("SELECT count(*) FROM pg_roles WHERE rolname = 'support_app'")).scalar() == 1
    print(f"\nConnected to database '{database}' as '{user}'")
    print("Tables:", ", ".join(tables))
    print("accounts.role column:", "yes" if has_role else "NO")
    print(f"Accounts: {accounts} (employees: {staff})")
    print("support_app user exists:", "yes" if app_user else "no (the app can still run as this admin user)")


def set_role(email, role):
    from . import db                      # for the e-mail fingerprint (uses EMAIL_HASH_KEY)
    fingerprint = db.email_fingerprint(email)
    with engine.begin() as conn:
        changed = conn.execute(text("UPDATE accounts SET role = :role WHERE email_hash = :fp"),
                               {"role": role, "fp": fingerprint}).rowcount
    if changed:
        print(f"{email} is now {'an employee (helpdesk)' if role == 'emp' else 'a customer'}.")
    else:
        print(f"No account for {email}. Create it first in the app (Create account tab).")


if "--make-staff" in sys.argv:
    set_role(sys.argv[sys.argv.index("--make-staff") + 1], "emp")
elif "--remove-staff" in sys.argv:
    set_role(sys.argv[sys.argv.index("--remove-staff") + 1], None)
else:
    move_old_tickets_table()
    run_file("schema.sql")
    with engine.connect() as conn:
        app_user = conn.execute(text("SELECT count(*) FROM pg_roles WHERE rolname = 'support_app'")).scalar() == 1
    if app_user:
        run_file("grants.sql")
    else:
        print("Skipped database/grants.sql (no support_app user yet)")
    check()
