"""Add users, role enum and tenant isolation columns."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_auth_tenants"
down_revision = "0003_job_metadata"
branch_labels = None
depends_on = None


def upgrade():
    roles_create = postgresql.ENUM(
        "ADMIN", "PRICING_ANALYST", "DISPATCHER", "VIEWER", name="userrole"
    )
    roles_create.create(op.get_bind(), checkfirst=True)
    roles_col = postgresql.ENUM(
        "ADMIN", "PRICING_ANALYST", "DISPATCHER", "VIEWER", name="userrole", create_type=False
    )

    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("role", roles_col, nullable=False),
        sa.Column("tenant_id", sa.String(100), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"])

    for table in ("transactions", "deliveries", "pricing_runs", "routing_runs", "jobs"):
        op.add_column(
            table, sa.Column("tenant_id", sa.String(100), nullable=False, server_default="default")
        )
        op.alter_column(table, "tenant_id", server_default=None)
        op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])
    op.drop_constraint("uq_transactions_idempotency", "transactions", type_="unique")
    op.create_unique_constraint(
        "uq_transactions_tenant_idempotency",
        "transactions",
        ["tenant_id", "sku_id", "store_id", "timestamp"],
    )


def downgrade():
    op.drop_constraint("uq_transactions_tenant_idempotency", "transactions", type_="unique")
    op.create_unique_constraint(
        "uq_transactions_idempotency", "transactions", ["sku_id", "store_id", "timestamp"]
    )
    for table in ("transactions", "deliveries", "pricing_runs", "routing_runs", "jobs"):
        op.drop_index(f"ix_{table}_tenant_id", table_name=table)
        op.drop_column(table, "tenant_id")
    op.drop_index("ix_users_tenant_id", table_name="users")
    op.drop_table("users")
    postgresql.ENUM(name="userrole").drop(op.get_bind(), checkfirst=True)
