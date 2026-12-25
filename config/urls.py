from django.contrib import admin
from django.http import HttpResponse
from django.urls import path

from agent import prompts
from api import dump
from api.api import api


@admin.site.admin_view
def system_prompts(request):
    """The agent's standing instructions, one page to read them in; they change only in code.
    Behind the admin's login like the rest of /admin/: this route sits outside the admin's own urls."""
    named = [(name, text) for name, text in vars(prompts).items() if name.endswith("_SYSTEM_PROMPT")]
    return HttpResponse("\n\n\n".join(f"--- {name} ---\n{text}" for name, text in named), content_type="text/plain; charset=utf-8")


urlpatterns = [
    path("admin/prompts/", system_prompts),
    path("admin/", admin.site.urls),
    path("api/dump", dump.dump),
    path("api/", api.urls),
]
