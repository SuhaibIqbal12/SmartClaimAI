"""Provisioning uses interactive passwords, never command-line secrets."""
import argparse
import getpass
import os
from .database import Database
from .service import ClaimService
from .contracts import Credentials, CustomerCreate, PolicyCreate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["create-admin", "seed-demo", "issue-reset", "prune-auth-limits"])
    args = parser.parse_args()
    service = ClaimService(Database(), os.getenv("SMARTCLAIM_EVIDENCE_DIR", "private-evidence"))
    try:
        if args.command == "create-admin":
            email = input("Administrator email: ")
            password = getpass.getpass("Password (at least 12 characters): ")
            service.add_admin(Credentials(email=email, password=password))
        elif args.command == "issue-reset":
            email = input("Verified account email: ")
            # Validation normalizes only the identifier, never an actual secret.
            email = Credentials(email=email, password="validation-placeholder").email
            if input("Independently verified account ownership? Type VERIFIED: ") != "VERIFIED":
                raise ValueError("Identity verification is required before recovery")
            token = service.issue_password_reset(email)
            print("One-use recovery code (expires in 15 minutes). Deliver privately to the verified owner:")
            print(token)
            return
        elif args.command == "prune-auth-limits":
            from sqlalchemy import delete
            from .models import AuthLimit, now
            with service.db.sessions.begin() as db:
                result = db.execute(delete(AuthLimit).where(AuthLimit.expires_at <= now()))
            print(f"Removed {result.rowcount} expired authentication counters.")
            return
        else:
            password = getpass.getpass("Development claimant password (at least 12 characters): ")
            for index, name in enumerate(("Maya Singh", "Rahul Sharma", "Aisha Khan"), start=1):
                email = name.split()[0].lower() + "@example.test"
                customer = service.add_customer(CustomerCreate(name=name, email=email, password=password))
                service.add_policy(PolicyCreate(claimant_id=customer["id"], policy_number=f"H0-4472{index}", policy_type="Homeowners (HO-3)",
                    effective_start="2026-01-01", effective_end="2026-12-31", coverages=["Development example only; human coverage review required"], deductibles={"all_perils": 1000}))
        print("Provisioning completed. No password is stored in source.")
    finally:
        service.db.close()


if __name__ == "__main__":
    main()
