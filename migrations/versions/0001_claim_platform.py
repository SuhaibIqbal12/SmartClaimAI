"""Initial claims platform schema; immutable migration metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def timestamps():
    return [sa.Column("created_at", sa.DateTime(), nullable=False), sa.Column("updated_at", sa.DateTime(), nullable=False)]


def upgrade():
    op.create_table("claimants", sa.Column("id", sa.String(32), primary_key=True), sa.Column("name", sa.String(150), nullable=False),
                    sa.Column("phone", sa.String(40)), sa.Column("email", sa.String(254), nullable=False, unique=True), *timestamps(), mysql_engine="InnoDB", mysql_charset="utf8mb4")
    op.create_table("accounts", sa.Column("id", sa.String(32), primary_key=True), sa.Column("email", sa.String(254), nullable=False, unique=True),
                    sa.Column("password_hash", sa.String(256), nullable=False), sa.Column("role", sa.String(20), nullable=False),
                    sa.Column("claimant_id", sa.String(32), sa.ForeignKey("claimants.id"), unique=True), *timestamps(), mysql_engine="InnoDB", mysql_charset="utf8mb4")
    op.create_table("login_sessions", sa.Column("token_hash", sa.String(64), primary_key=True),
                    sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id"), nullable=False), sa.Column("expires_at", sa.DateTime(), nullable=False), mysql_engine="InnoDB", mysql_charset="utf8mb4")
    op.create_index("ix_login_sessions_account_id", "login_sessions", ["account_id"])
    op.create_index("ix_login_sessions_expires_at", "login_sessions", ["expires_at"])
    op.create_table("policies", sa.Column("id", sa.String(32), primary_key=True), sa.Column("claimant_id", sa.String(32), sa.ForeignKey("claimants.id"), nullable=False),
                    sa.Column("policy_number", sa.String(80), nullable=False, unique=True), sa.Column("normalized_number", sa.String(80), nullable=False, unique=True),
                    sa.Column("policy_type", sa.String(100), nullable=False), sa.Column("status", sa.String(30), nullable=False),
                    sa.Column("effective_start", sa.Date(), nullable=False), sa.Column("effective_end", sa.Date(), nullable=False),
                    sa.Column("terms", sa.JSON(), nullable=False), sa.UniqueConstraint("id", "claimant_id", name="uq_policy_owner"), *timestamps(), mysql_engine="InnoDB", mysql_charset="utf8mb4")
    op.create_index("ix_policies_claimant_id", "policies", ["claimant_id"])
    op.create_table("claims", sa.Column("id", sa.String(32), primary_key=True),
                    sa.Column("claimant_id", sa.String(32), sa.ForeignKey("claimants.id"), nullable=False), sa.Column("policy_id", sa.String(32), nullable=False),
                    sa.Column("idempotency_key", sa.String(100), nullable=False), sa.Column("incident_date", sa.Date()), sa.Column("incident_time", sa.String(40)),
                    sa.Column("location", sa.String(1000)), sa.Column("description", sa.Text()), sa.Column("damage", sa.Text()),
                    sa.Column("status", sa.String(40), nullable=False), sa.Column("version", sa.Integer(), nullable=False),
                    sa.Column("workflow", sa.JSON(), nullable=False), sa.Column("provenance", sa.JSON(), nullable=False), sa.Column("corrections", sa.JSON(), nullable=False),
                    sa.ForeignKeyConstraint(["policy_id", "claimant_id"], ["policies.id", "policies.claimant_id"], name="fk_claim_policy_owner"),
                    sa.UniqueConstraint("claimant_id", "idempotency_key", name="uq_claim_request"), *timestamps(), mysql_engine="InnoDB", mysql_charset="utf8mb4")
    for col in ("claimant_id", "policy_id", "status"):
        op.create_index("ix_claims_" + col, "claims", [col])
    op.create_table("conversation_turns", sa.Column("id", sa.String(32), primary_key=True), sa.Column("claim_id", sa.String(32), sa.ForeignKey("claims.id"), nullable=False),
                    sa.Column("turn_id", sa.String(100), nullable=False), sa.Column("position", sa.Integer(), nullable=False), sa.Column("speaker", sa.String(20), nullable=False),
                    sa.Column("text", sa.Text(), nullable=False), sa.Column("created_at", sa.DateTime(), nullable=False), sa.UniqueConstraint("claim_id", "turn_id", name="uq_claim_turn"), mysql_engine="InnoDB", mysql_charset="utf8mb4")
    op.create_index("ix_conversation_turns_claim_id", "conversation_turns", ["claim_id"])
    op.create_table("evidence", sa.Column("id", sa.String(32), primary_key=True), sa.Column("claim_id", sa.String(32), sa.ForeignKey("claims.id"), nullable=False),
                    sa.Column("request_key", sa.String(100), nullable=False), sa.Column("storage_key", sa.String(100), nullable=False, unique=True),
                    sa.Column("file_name", sa.String(150), nullable=False), sa.Column("mime_type", sa.String(40), nullable=False), sa.Column("byte_count", sa.Integer(), nullable=False),
                    sa.Column("sha256", sa.String(64), nullable=False), sa.Column("analysis_status", sa.String(30), nullable=False), sa.Column("verification_status", sa.String(30), nullable=False),
                    sa.Column("details", sa.JSON(), nullable=False), sa.UniqueConstraint("claim_id", "request_key", name="uq_evidence_request"), *timestamps(), mysql_engine="InnoDB", mysql_charset="utf8mb4")
    op.create_index("ix_evidence_claim_id", "evidence", ["claim_id"])


def downgrade():
    for table in ("evidence", "conversation_turns", "claims", "policies", "login_sessions", "accounts", "claimants"):
        op.drop_table(table)
