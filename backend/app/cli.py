"""Server-side administrative provisioning CLI.

Public signup always creates a `manager`. Use this trusted process, with direct
database access, to create additional managers or administrators:

    python -m app.cli create-user --email admin@example.com --username admin_user --role admin
"""

import argparse
import getpass
import sys

from app.core.permissions import Role
from app.core.security import password_policy_errors
from app.db.session import SessionLocal
from app.services import auth_service
from app.schemas.auth import USERNAME_PATTERN, USERNAME_HELP


def _prompt_password() -> str:
    password = getpass.getpass("Password: ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise SystemExit("Passwords do not match.")
    errors = password_policy_errors(password)
    if errors:
        raise SystemExit(" ".join(errors))
    return password


def create_user(args: argparse.Namespace) -> int:
    username = args.username.strip().lower()
    if not USERNAME_PATTERN.fullmatch(username):
        raise SystemExit(USERNAME_HELP)
    password = _prompt_password()
    with SessionLocal() as db:
        try:
            user = auth_service.provision_user(
                db, email=args.email, username=username, password=password, role=Role(args.role)
            )
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
    print(f"Created {user.role.value} account: {user.username} <{user.email}> ({user.id})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lattice administrative commands")
    subparsers = parser.add_subparsers(dest="command", required=True)
    create = subparsers.add_parser("create-user", help="Create a user directly in the database")
    create.add_argument("--email", required=True)
    create.add_argument("--username", required=True)
    create.add_argument("--role", choices=[role.value for role in Role], default=Role.MANAGER.value)
    create.set_defaults(func=create_user)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
