"""Shared authentication limits, redacted audit events and account recovery."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("accounts", sa.Column("reset_hash", sa.String(64)))
    op.add_column("accounts", sa.Column("reset_expires_at", sa.DateTime()))
    op.create_index("uq_accounts_reset_hash", "accounts", ["reset_hash"], unique=True)
    op.create_table("auth_limits", sa.Column("key", sa.String(64), primary_key=True),
                    sa.Column("attempts", sa.Integer(), nullable=False), sa.Column("expires_at", sa.DateTime(), nullable=False),
                    mysql_engine="InnoDB", mysql_charset="utf8mb4")
    op.create_index("ix_auth_limits_expires_at", "auth_limits", ["expires_at"])
    op.create_table("security_events", sa.Column("id", sa.String(32), primary_key=True),
                    sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id")),
                    sa.Column("action", sa.String(40), nullable=False), sa.Column("outcome", sa.String(20), nullable=False),
                    sa.Column("resource_id", sa.String(32)), sa.Column("created_at", sa.DateTime(), nullable=False),
                    mysql_engine="InnoDB", mysql_charset="utf8mb4")
    op.create_index("ix_security_events_account_id", "security_events", ["account_id"])
    op.create_index("ix_security_events_created_at", "security_events", ["created_at"])


def downgrade():
    op.drop_table("security_events")
    op.drop_table("auth_limits")
    op.drop_index("uq_accounts_reset_hash", table_name="accounts")
    op.drop_column("accounts", "reset_expires_at")
    op.drop_column("accounts", "reset_hash")
