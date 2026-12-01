"""
Seed users for LOCAL TESTING. One command, safe to run again:

    python -m backend.seed

Creates (or resets to the test password) these accounts, already verified (no e-mail code needed):

    customer@example.test   Customer123!   customer, orders RG-1006 and RG-1011
    staff@example.test      Staff12345!    employee (helpdesk)
    aisha / daniel / mei / ravi / sara @example.test   Customer123!   more example customers with orders

WARNING: test accounts with published passwords. Remove them before any real use:
    DELETE FROM accounts WHERE email_hash IN (...)   -- or drop and recreate the database

Needs DATABASE_URL in .env with an admin user (for example postgres), because it sets the staff role.
Run database setup first:  python -m backend.setup_database
"""
import json

from . import db
from . import tools

CUSTOMER_PASSWORD = "Customer123!"     # test only
STAFF_PASSWORD = "Staff12345!"         # test only
STAFF_EMAIL = "staff@example.test"


def make_account(email: str, password: str, role=None):
    fingerprint = db.email_fingerprint(email)
    created = not db.account_exists(fingerprint)
    db.save_password(fingerprint, db.hash_password(password))       # creates it, or resets the test password
    db.run("UPDATE accounts SET role = :role WHERE email_hash = :fp", role=role, fp=fingerprint)
    return "created" if created else "already there (test password reset)"


def main():
    orders = json.loads((tools.DATA / "orders.json").read_text(encoding="utf-8"))
    customers = {}
    for order in orders:
        customers.setdefault(order["customer_email"].lower(), []).append(order["order_id"])

    print("Seed users (LOCAL TESTING ONLY):")
    print(f"  {STAFF_EMAIL:<24} {STAFF_PASSWORD:<14} staff     {make_account(STAFF_EMAIL, STAFF_PASSWORD, 'emp')}")
    for email, order_ids in customers.items():
        status = make_account(email, CUSTOMER_PASSWORD)
        print(f"  {email:<24} {CUSTOMER_PASSWORD:<14} customer  {status}  ({', '.join(order_ids)})")
    print("Remove these accounts before any real use.")


if __name__ == "__main__":
    main()
