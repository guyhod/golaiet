import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Peer is now MCPAgent, with one permission in place of three."""

    dependencies = [
        ("chat", "0006_guys_agent"),
    ]

    operations = [
        migrations.RemoveConstraint(model_name="peer", name="one_agent_speaks_for_guy"),
        migrations.RenameModel(old_name="Peer", new_name="MCPAgent"),
        migrations.RenameField(model_name="conversation", old_name="peer", new_name="mcp_agent"),
        migrations.RenameField(model_name="mcpagent", old_name="speaks_for_guy", new_name="speaks_for_admin"),
        migrations.RemoveField(model_name="mcpagent", name="may_record"),
        migrations.RemoveField(model_name="mcpagent", name="sees_life"),
        migrations.AlterModelOptions(
            name="mcpagent",
            options={"ordering": ["name"], "verbose_name": "MCP agent"},
        ),
        migrations.AlterField(
            model_name="conversation",
            name="mcp_agent",
            field=models.OneToOneField(
                blank=True,
                help_text="The agent on the other side; empty for the admin's own conversation.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="conversation",
                to="chat.mcpagent",
            ),
        ),
        migrations.AlterField(
            model_name="mcpagent",
            name="speaks_for_admin",
            field=models.BooleanField(
                default=False,
                help_text="The admin talks with Golaiet through this agent: full access, and it gets the alerts and the Friday brief. One agent at most. Off: questions only, and nothing of the life trackers.",
            ),
        ),
        migrations.AddConstraint(
            model_name="mcpagent",
            constraint=models.UniqueConstraint(
                condition=models.Q(("speaks_for_admin", True)),
                fields=("speaks_for_admin",),
                name="one_agent_speaks_for_admin",
                violation_error_message="Another agent already speaks for the admin: turn that off first.",
            ),
        ),
    ]
