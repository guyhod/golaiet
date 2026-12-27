"""The door as a process: `manage.py agent_door`. The `door` service in compose, `make door` on the Mac."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Serve other agents over MCP on HTTP (blocking): send_message and read_messages, at /mcp."

    def add_arguments(self, parser):
        parser.add_argument("--host", default="127.0.0.1")
        parser.add_argument("--port", type=int, default=8004)

    def handle(self, *args, **options):
        import uvicorn

        from chat import door

        uvicorn.run(door.app(), host=options["host"], port=options["port"], log_config=None, access_log=False)
