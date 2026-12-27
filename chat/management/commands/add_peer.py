"""Give another agent a way in: `manage.py add_peer <name> --about "..."`.

Prints the agent's token, once: only its hash is kept. A token that was lost
or seen by somebody else is replaced with --new-token, and the old one stops
working at once. Permissions and turning an agent off are in the admin, under
Peers."""
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import slug_re

from chat import peers
from chat.models import Peer
from scheduler.management.commands.seed_jobs import SEED
from scheduler.models import Job


class Command(BaseCommand):
    help = "Create an agent that may talk to Golaiet and print its token, or replace an existing one's token."

    def add_arguments(self, parser):
        parser.add_argument("name", help="Short, lowercase, hyphens: robot, laptop-claude.")
        parser.add_argument("--about", default="", help="Who the agent is, in a sentence. Golaiet reads it with every message.")
        parser.add_argument("--may-record", action="store_true", help="Its messages may change what is tracked, not only ask.")
        parser.add_argument("--sees-life", action="store_true", help="It may see Guy's life trackers.")
        parser.add_argument("--speaks-for-guy", action="store_true",
                            help="Guy talks through it: it reaches everything he does, and gets the alerts and the Friday brief.")
        parser.add_argument("--new-token", action="store_true", help="The agent exists: replace its token and change nothing else.")

    def handle(self, *args, name, **options):
        token, token_hash = peers.new_token()
        existing = Peer.objects.filter(name=name)
        if options["new_token"]:
            if not existing.update(token_hash=token_hash):
                raise CommandError(f"There is no agent named {name}.")
        elif existing.exists():
            raise CommandError(f"{name} exists. --new-token replaces its token; everything else about it is in the admin, under Peers.")
        elif not slug_re.match(name) or len(name) > 40:
            raise CommandError("A name is letters, digits, hyphens and underscores, 40 at most.")
        elif options["speaks_for_guy"] and Peer.objects.filter(speaks_for_guy=True).exists():
            raise CommandError("Another agent already speaks for Guy: turn that off first, in the admin under Peers.")
        else:
            Peer.objects.create(name=name, token_hash=token_hash, about=options["about"],
                                may_record=options["may_record"], sees_life=options["sees_life"],
                                speaks_for_guy=options["speaks_for_guy"])
        # A database from before this code has no job for agents' messages until seed_jobs runs; without it they would wait for ever.
        job = next(fields for fields in SEED if fields["name"] == "peer_reply")
        Job.objects.get_or_create(name=job["name"], defaults=job)
        self.stdout.write(token)
        self.stderr.write(f"This is {name}'s token, shown this once. It goes in the header `Authorization: Bearer <token>`.")
