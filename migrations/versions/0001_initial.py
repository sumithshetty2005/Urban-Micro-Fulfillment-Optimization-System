"""Initial PostGIS persistence schema."""

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geography
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.create_table(
        "transactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sku_id", sa.String(100), nullable=False),
        sa.Column("store_id", sa.String(100), nullable=False, server_default="default"),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Float(), nullable=False),
        sa.Column("wholesale_cost", sa.Float(), nullable=False, server_default="0"),
        sa.Column("competitor_price", sa.Float(), nullable=False),
        sa.Column("promo_flag", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("temperature", sa.Float(), nullable=False, server_default="0"),
        sa.Column("rain", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("weekend", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("festival", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("holiday", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("time_of_day", sa.String(30), nullable=False, server_default="Morning"),
        sa.UniqueConstraint("sku_id", "store_id", "timestamp", name="uq_transactions_idempotency"),
    )
    op.create_index("ix_transactions_sku_timestamp", "transactions", ["sku_id", "timestamp"])

    status_create = postgresql.ENUM("PENDING", "ASSIGNED", "DELIVERED", name="deliverystatus")
    status_create.create(op.get_bind(), checkfirst=True)
    status_col = postgresql.ENUM(
        "PENDING", "ASSIGNED", "DELIVERED", name="deliverystatus", create_type=False
    )

    op.create_table(
        "deliveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.String(100), nullable=False, unique=True),
        sa.Column("customer_location", Geography(geometry_type="POINT", srid=4326), nullable=False),
        sa.Column("weight_kg", sa.Float(), nullable=False),
        sa.Column("time_window_start", sa.DateTime(timezone=True)),
        sa.Column("time_window_end", sa.DateTime(timezone=True)),
        sa.Column("status", status_col, nullable=False, server_default="PENDING"),
        sa.Column("batch_id", sa.String(100)),
    )
    op.create_index(
        "ix_deliveries_customer_location",
        "deliveries",
        ["customer_location"],
        postgresql_using="gist",
    )
    op.create_table(
        "pricing_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sku_id", sa.String(100), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("output", sa.JSON(), nullable=False),
        sa.Column("audit_trail", sa.Text()),
    )
    op.create_index("ix_pricing_runs_sku_id", "pricing_runs", ["sku_id"])
    op.create_table(
        "routing_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("output", sa.JSON(), nullable=False),
        sa.Column("audit_trail", sa.Text()),
    )


def downgrade():
    op.drop_table("routing_runs")
    op.drop_index("ix_pricing_runs_sku_id", table_name="pricing_runs")
    op.drop_table("pricing_runs")
    op.drop_index("ix_deliveries_customer_location", table_name="deliveries")
    op.drop_table("deliveries")
    op.drop_index("ix_transactions_sku_timestamp", table_name="transactions")
    op.drop_table("transactions")
    postgresql.ENUM(name="deliverystatus").drop(op.get_bind(), checkfirst=True)
