"""Provision the first user (or add another account) from an interactive shell."""

import argparse
import asyncio
import getpass

from sqlalchemy import select

from backend.database.models import User, UserRole
from backend.database.session import SessionLocal
from backend.security import hash_password


async def create_user(email: str, role: UserRole, tenant_id: str, password: str) -> None:
    async with SessionLocal() as session:
        existing = await session.scalar(select(User).where(User.email == email))
        if existing:
            raise SystemExit(f"A user with {email!r} already exists")
        session.add(
            User(
                email=email,
                role=role,
                tenant_id=tenant_id,
                hashed_password=hash_password(password),
                is_active=True,
            )
        )
        await session.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--role", choices=[role.value for role in UserRole], default="ADMIN")
    parser.add_argument("--tenant-id", default="default")
    args = parser.parse_args()
    password = getpass.getpass("Password: ")
    if len(password) < 12:
        raise SystemExit("Choose a password with at least 12 characters")
    asyncio.run(
        create_user(args.email.strip().lower(), UserRole(args.role), args.tenant_id, password)
    )
    print(f"Created {args.role} account for {args.email.strip().lower()}")


if __name__ == "__main__":
    main()
