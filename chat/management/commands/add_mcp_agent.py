"""Give another agent a way in: `manage.py add_mcp_agent <name> --about "..."`.

An agent that can ask for a code itself is paired instead, with no token to
carry (chat/pairing.py). Prints the agent's token, once: only its hash is kept. A token that was lost
or seen by somebody else is replaced with --new-token, and the old one stops
working at once. --speaks-for-admin gives full access at once; an agent that asks can be given
it later. That and turning an agent off are in the admin site, under MCP agents."""
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import slug_re

from chat import mcp_agents
from chat.models import MCPAgent


class Command(BaseCommand):
    help = "Create an agent that may talk to Golaiet and print its token, or replace an existing one's token."

    def add_arguments(self, parser):
        parser.add_argument("name", help="Short, lowercase, hyphens: robot, laptop-claude.")
        parser.add_argument("--about", default="", help="Who the agent is, in a sentence. Golaiet reads it with every message.")
        parser.add_argument("--speaks-for-admin", action="store_true",
                            help="The admin talks through it: full access, and it gets the alerts and the Friday brief.")
        parser.add_argument("--new-token", action="store_true", help="The agent exists: replace its token and change nothing else.")

    def handle(self, *args, name, **options):
        agent = MCPAgent.objects.filter(name=name).first()
        if options["new_token"]:
            if agent is None:
                raise CommandError(f"There is no agent named {name}.")
        elif agent:
            raise CommandError(f"{name} exists. --new-token replaces its token; everything else about it is in the admin site, under MCP agents.")
        elif not slug_re.match(name) or len(name) > 40:
            raise CommandError("A name is letters, digits, hyphens and underscores, 40 at most.")
        elif options["speaks_for_admin"] and MCPAgent.admins():
            raise CommandError("Another agent already speaks for the admin: turn that off first, in the admin site under MCP agents.")
        else:
            agent = mcp_agents.add(name, about=options["about"], speaks_for_admin=options["speaks_for_admin"])
        token = mcp_agents.give_fixed_token(agent)
        self.stdout.write(token)
        self.stderr.write(f"This is {name}'s token, shown this once. It goes in the header `Authorization: Bearer <token>`.")
