"""Store per-user ChatGPT plan connections."""

import sqlalchemy as sa

from alembic import op

revision = "0067_chatgpt_connections"
down_revision = "0066_marketing_email_consent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chatgpt_connections",
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("encrypted_profiles", sa.Text(), nullable=False),
        sa.Column("grant_id", sa.String(36)),
        sa.Column("problem", sa.String(32)),
    )


def downgrade() -> None:
    op.drop_table("chatgpt_connections")
