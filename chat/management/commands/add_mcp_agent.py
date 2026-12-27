"""Give another agent a way in: `manage.py add_mcp_agent <name> --about "..."`.

Prints the agent's token, once: only its hash is kept. A token that was lost
or seen by somebody else is replaced with --new-token, and the old one stops
working at once. Who speaks for the admin, and turning an agent off, are in the admin site,
under MCP agents."""
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import slug_re

from chat import mcp_agents
from chat.models import MCPAgent
from scheduler.management.commands.seed_jobs import SEED
from scheduler.models import Job


class Command(BaseCommand):
    help = "Create an agent that may talk to Golaiet and print its token, or replace an existing one's token."

    def add_arguments(self, parser):
        parser.add_argument("name", help="Short, lowercase, hyphens: robot, laptop-claude.")
        parser.add_argument("--about", default="", help="Who the agent is, in a sentence. Golaiet reads it with every message.")
        parser.add_argument("--speaks-for-admin", action="store_true",
                            help="The admin talks through it: full access, and it gets the alerts and the Friday brief.")
        parser.add_argument("--new-token", action="store_true", help="The agent exists: replace its token and change nothing else.")

    def handle(self, *args, name, **options):
        token, token_hash = mcp_agents.new_token()
        existing = MCPAgent.objects.filter(name=name)
        if options["new_token"]:
            if not existing.update(token_hash=token_hash):
                raise CommandError(f"There is no agent named {name}.")
        elif existing.exists():
            raise CommandError(f"{name} exists. --new-token replaces its token; everything else about it is in the admin site, under MCP agents.")
        elif not slug_re.match(name) or len(name) > 40:
            raise CommandError("A name is letters, digits, hyphens and underscores, 40 at most.")
        elif options["speaks_for_admin"] and MCPAgent.objects.filter(speaks_for_admin=True).exists():
            raise CommandError("Another agent already speaks for the admin: turn that off first, in the admin site under MCP agents.")
        else:
            MCPAgent.objects.create(name=name, token_hash=token_hash, about=options["about"],
                                speaks_for_admin=options["speaks_for_admin"])
        # A database from before this code has no job for agents' messages until seed_jobs runs; without it they would wait for ever.
        job = next(fields for fields in SEED if fields["name"] == "mcp_agent_reply")
        Job.objects.get_or_create(name=job["name"], defaults=job)
        self.stdout.write(token)
        self.stderr.write(f"This is {name}'s token, shown this once. It goes in the header `Authorization: Bearer <token>`.")
