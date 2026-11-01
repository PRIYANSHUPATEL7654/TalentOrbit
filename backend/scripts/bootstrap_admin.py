
import argparse
import sys
from pathlib import Path

# Allow this script to import the application when run from the project root.
BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select

from app.database import SessionLocal
from app.models import User


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Promote an existing TalentOrbit user to administrator."
    )
    parser.add_argument(
        "--email",
        required=True,
        help="Exact email address of the existing TalentOrbit user.",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Confirm that this user should receive administrator access.",
    )
    args = parser.parse_args()

    email = args.email.strip().lower()

    if not args.confirm:
        print("No changes made. Review the email and rerun with --confirm.")
        return 1

    with SessionLocal() as db:
        user = db.scalar(
            select(User).where(User.email == email)
        )

        if user is None:
            print(
                "User not found. Sign in to TalentOrbit with this account first, "
                "then rerun this script."
            )
            return 1

        user.role = "admin"
        user.is_active = True
        db.commit()

        print("Administrator access enabled for the specified user.")
        print(f"Role: {user.role}")
        print(f"Active: {user.is_active}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
