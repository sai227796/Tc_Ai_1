import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.create_table(
        "conversations",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("title", sa.String, nullable=False),
        sa.Column("updated", sa.String),
        sa.Column("messages", sa.JSON),
    )


def downgrade():
    op.drop_table("conversations")
