"""
Small tools for the system admin.

    docker compose exec api python -m app.cli create-officer OFF-002 "Full Name"
    docker compose exec api python -m app.cli reset-password officer OFF-002
    docker compose exec api python -m app.cli disable officer OFF-002
    docker compose exec api python -m app.cli demo-logins
    docker compose exec worker python -m app.cli top-up 1000000      (test rupees for the insurer)
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
import time

from sqlalchemy import delete, select

from .bootstrap import readable_password
from .catalog import rupees
from .config import get_settings
from .db import session_scope
from .models import AuditEntry, Farmer, LoginSession, User
from .security import hash_password


def ask_password() -> tuple[str, bool]:
    """Typed twice, or generated when there is no keyboard or nothing is typed."""
    if sys.stdin.isatty():
        first = getpass.getpass("New password (press Enter to generate one): ")
        if first:
            if len(first) < 8:
                sys.exit("The password needs at least 8 characters.")
            if getpass.getpass("Again: ") != first:
                sys.exit("The two passwords are different. Nothing was changed.")
            return first, False
    return readable_password(), True


def find(db, role: str, login: str) -> User:
    user = db.scalar(select(User).where(User.role == role, User.login == (login.upper() if role == "officer" else login)))
    if user is None:
        sys.exit(f"There is no {role} with the login {login}.")
    return user


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-officer")
    create.add_argument("officer_id")
    create.add_argument("name")
    for name in ("reset-password", "disable", "enable"):
        command = commands.add_parser(name)
        command.add_argument("role", choices=["farmer", "officer"])
        command.add_argument("login")
    commands.add_parser("demo-logins").add_argument("--json", action="store_true", help="for the browser tests")
    commands.add_parser("top-up").add_argument("rupees", type=int)
    commands.add_parser("qr").add_argument("link")
    commands.add_parser("repair-chain", help="write records again that the blockchain lost, for example in a power cut")
    args = parser.parse_args()

    if args.command == "qr":
        import segno
        return segno.make(args.link, error="m").terminal(compact=True)

    if args.command == "demo-logins":
        words = json.loads(get_settings().secret("demo_passwords.json"))
        if args.json:
            return print(json.dumps(words))
        if not get_settings().demo_data:
            sys.exit("The demo data is switched off (DEMO_DATA in .env).")
        from .demo import FARMERS
        # right after the first start, the demo people are still being created
        for attempt in range(60):
            with session_scope() as db:
                officer = db.scalar(select(User).where(User.role == "officer", User.is_demo))
                farmers = db.scalars(select(User).join(Farmer).where(User.is_demo).order_by(Farmer.number)).all()
                complete = db.scalar(select(AuditEntry.id).where(AuditEntry.action == "demo_loaded").limit(1)) is not None
            if complete or (officer and len(farmers) == len(FARMERS)):
                break
            if attempt == 0:
                print("The demo people are being created, one moment ...", file=sys.stderr)
            time.sleep(1)
        else:
            sys.exit("The demo data is not loaded. Look at: docker compose logs demo")
        if not complete:
            print("Demo claims are still being added. They are all there in about a minute.\n")
        print(f"OFFICER PORTAL\n  Officer ID: {officer.login}\n  Password:   {words['officer']}\n")
        print(f"FARMER PORTAL (the same password for all {len(farmers)} demo farmers)\n  Password:   {words['farmer']}")
        for farmer in farmers:
            print(f"  {farmer.login}   {farmer.name}")
        return
    if args.command == "repair-chain":
        from .models import ChainDeployment
        from .services.chain import get_chain
        from .services.repair import same_chain, write_lost_records_again
        with session_scope() as db:
            row = db.get(ChainDeployment, 1)
            if not row or not row.ready or not same_chain(db, get_chain(), row):
                sys.exit("This is not the blockchain of this database. Restore the backup in which both belong together.")
            names = write_lost_records_again(db, get_chain())
        if not names:
            return print("Nothing is missing on the blockchain.")
        print(f"{len(names)} records are missing and are being written again, as they are in the database now:")
        return print("\n".join("  " + name for name in names))
    if args.command == "top-up":
        from .services.chain import get_chain
        chain = get_chain()
        if "admin" not in chain.keys:
            sys.exit("Only the worker has the key for this: docker compose exec worker python -m app.cli top-up <rupees>")
        with session_scope() as db:
            if args.rupees <= 0 or not chain.attach(db):
                sys.exit("The blockchain is not ready, or the amount is wrong.")
        chain.send_and_wait("admin", call=chain.contract("TestRupee").functions.mint(chain.addresses["PayoutVault"], args.rupees * 100))
        print(f"The insurer's account now has {rupees(chain.insurer_balance())} (test money).")
        return

    with session_scope() as db:
        if args.command == "create-officer":
            login = args.officer_id.strip().upper()
            if not login or len(login) > 40 or db.scalar(select(User.id).where(User.role == "officer", User.login == login)):
                sys.exit(f"The officer ID {login} is empty, too long or already used.")
            password, made = ask_password()
            db.add(User(role="officer", login=login, name=args.name.strip(), password_hash=hash_password(password)))
            print(f"Officer {login} was created." + (f" Password: {password}" if made else ""))
            return
        user = find(db, args.role, args.login)
        if args.command == "reset-password":
            password, made = ask_password()
            user.password_hash = hash_password(password)
            print("The password was changed." + (f" New password: {password}" if made else ""))
        else:
            user.active = args.command == "enable"
            print(f"The account is {'active' if user.active else 'disabled'} now.")
        db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))      # log out everywhere


if __name__ == "__main__":
    main()
