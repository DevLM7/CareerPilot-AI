"""unified recruitment workspace

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('provider_usage',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('provider', sa.String(40), nullable=False),
        sa.Column('task', sa.String(40), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('input_chars', sa.Integer(), nullable=False),
        sa.Column('output_chars', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('imported_reports',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=150), nullable=False),
    sa.Column('fingerprint', sa.String(length=64), nullable=False),
    sa.Column('records', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('fingerprint')
    )
    op.create_table('lead_searches',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=150), nullable=False),
    sa.Column('filters', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )
    op.create_table('lead_opportunities',
    sa.Column('recruiter_id', sa.Integer(), nullable=False),
    sa.Column('job_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['recruiter_id'], ['recruiters.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('recruiter_id', 'job_id')
    )
    op.create_table('workspace_drafts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('source_key', sa.String(length=100), nullable=False),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('state', sa.String(length=20), nullable=False),
    sa.Column('recruiter_id', sa.Integer(), nullable=True),
    sa.Column('job_id', sa.Integer(), nullable=True),
    sa.Column('resume_id', sa.Integer(), nullable=True),
    sa.Column('history', sa.JSON(), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['recruiter_id'], ['recruiters.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['resume_id'], ['resumes.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('source_key')
    )
    op.create_table('mail_context',
    sa.Column('email_id', sa.Integer(), nullable=False),
    sa.Column('recruiter_id', sa.Integer(), nullable=True),
    sa.Column('thread_id', sa.String(length=160), nullable=True),
    sa.ForeignKeyConstraint(['email_id'], ['recruitment_email.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['recruiter_id'], ['recruiters.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('email_id')
    )
    with op.batch_alter_table('mail_context', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_mail_context_thread_id'), ['thread_id'], unique=False)

    with op.batch_alter_table('automation_schedules', schema=None) as batch_op:
        batch_op.add_column(sa.Column('wall_time', sa.String(length=5), nullable=True))
        batch_op.add_column(sa.Column('timezone', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('signature', sa.String(length=64), nullable=True))
        batch_op.create_index(batch_op.f('ix_automation_schedules_signature'), ['signature'], unique=True)

    with op.batch_alter_table('recruiters', schema=None) as batch_op:
        batch_op.add_column(sa.Column('location', sa.String(length=180), nullable=True))
        batch_op.add_column(sa.Column('alumni', sa.String(length=180), nullable=True))

    op.execute(sa.text("""
        INSERT INTO workspace_drafts
          (source_key, kind, body, state, recruiter_id, history, revision, created_at, updated_at)
        SELECT 'legacy:' || CAST(id AS VARCHAR), kind, message, 'draft', recruiter_id, '[]', 1, created_at, created_at
          FROM recruiter_interactions WHERE kind IN ('connection', 'message', 'email', 'follow_up', 'draft')
    """))


def downgrade():
    op.drop_table('provider_usage')
    op.drop_column('recruiters', 'alumni')
    op.drop_column('recruiters', 'location')
    op.drop_index('ix_automation_schedules_signature', table_name='automation_schedules')
    op.drop_column('automation_schedules', 'signature')
    op.drop_column('automation_schedules', 'timezone')
    op.drop_column('automation_schedules', 'wall_time')

    with op.batch_alter_table('mail_context', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_mail_context_thread_id'))

    op.drop_table('mail_context')
    op.drop_table('workspace_drafts')
    op.drop_table('lead_opportunities')
    op.drop_table('lead_searches')
    op.drop_table('imported_reports')

