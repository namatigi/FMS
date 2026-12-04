"""Create the first platform administrator of a new deployment.

Without the demo seed a fresh database has no users, so nobody can sign in to create one in the
portal. This command creates a platform_admin; everyone else is then added in the portal.

    python manage.py fms_create_admin --email admin@example.org --name "Jane Banda"

The password is read from FMS_ADMIN_PASSWORD, or asked for (twice) at a terminal. It is never a
command-line argument, which would end up in shell history and process listings.

If a user with that e-mail already exists, nothing is changed (exit 0), so it is safe to run on
every start (docker-entrypoint.sh does when FMS_ADMIN_EMAIL is set).
"""

from __future__ import annotations

import getpass
import os
import re
import sys

from django.core.management.base import BaseCommand, CommandError

from fms_cloud.common.crypto import hash_password
from fms_cloud.common.db import tx
from fms_cloud.core.audit import audit

MIN_PASSWORD = 10  # same rule as creating a user in the portal (admin.py: Str(10, 200))
MAX_PASSWORD = 200
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Command(BaseCommand):
    help = "Create a platform administrator if no user has that e-mail (password from FMS_ADMIN_PASSWORD or a prompt)."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--name", required=True, help="full name shown in the portal")
        parser.add_argument(
            "--only-if-no-admin",
            action="store_true",
            help="do nothing if any platform administrator exists (docker-entrypoint.sh: a forgotten FMS_ADMIN_* "
            "must not re-create an admin after the first one changed their e-mail)",
        )

    def handle(self, *args, **opts):
        email = opts["email"].strip().lower()
        name = opts["name"].strip()
        if not EMAIL_RE.match(email):
            raise CommandError(f"not a valid e-mail address: {email!r}")
        if not name:
            raise CommandError("--name must not be empty")

        with tx() as c:
            if opts.get("only_if_no_admin") and c.scalar("SELECT count(*)::int FROM fms.users WHERE role = 'platform_admin'"):
                self.stdout.write("a platform administrator already exists: nothing changed")
                return
            existing = c.one("SELECT role FROM fms.users WHERE email = $1", [email])
        if existing:
            self.stdout.write(f"user {email} already exists (role {existing['role']}): nothing changed")
            return

        password = self._password()
        with tx() as c:
            # ON CONFLICT: two instances starting at once must not both fail or both insert.
            row = c.one(
                """INSERT INTO fms.users (email, full_name, password_hash, role)
                   VALUES ($1, $2, $3, 'platform_admin')
                   ON CONFLICT (email) DO NOTHING
                   RETURNING id""",
                [email, name, hash_password(password)],
            )
            if row is None:
                self.stdout.write(f"user {email} already exists: nothing changed")
                return
            audit(
                c,
                None,
                "admin.user.create",
                entity="user",
                entity_id=row["id"],
                details={"email": email, "role": "platform_admin", "via": "fms_create_admin"},
                actor_type="system",
            )
        self.stdout.write(f"created platform administrator {email}")

    def _password(self) -> str:
        password = os.environ.get("FMS_ADMIN_PASSWORD")
        if password is None:
            if not sys.stdin.isatty():
                raise CommandError("set FMS_ADMIN_PASSWORD, or run at a terminal to be asked for the password")
            password = getpass.getpass("Password: ")
            if getpass.getpass("Repeat password: ") != password:
                raise CommandError("the passwords do not match")
        if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
            raise CommandError(f"the password must be {MIN_PASSWORD} to {MAX_PASSWORD} characters")
        return password
