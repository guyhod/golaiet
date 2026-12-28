"""The admin's login, with a limit on failed tries. The page is reached from the internet, and whoever passes
it can let an agent in. The limit is for each address and not for all of them together: a limit that
strangers can use up would lock the admin out of his own site."""
from datetime import timedelta

from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.exceptions import ValidationError
from django.utils import timezone

from . import callers
from .models import FailedLogin

MOST_FAILED = 5
COUNTED_FOR = timedelta(minutes=15)


class AdminLogin(AdminAuthenticationForm):
    def clean(self):
        if not (self.cleaned_data.get("username") and self.cleaned_data.get("password")):
            return super().clean()
        headers = self.request.META
        address = callers.network(callers.address(headers.get("HTTP_CF_CONNECTING_IP", ""), headers["REMOTE_ADDR"]))
        FailedLogin.objects.filter(at__lt=timezone.now() - COUNTED_FOR).delete()
        # Counted as failed before the password is looked at, so that tries sent side by side are all counted.
        this = FailedLogin.objects.create(address=address)
        if FailedLogin.objects.filter(address=address).count() > MOST_FAILED:
            this.delete()   # a refused try does not make the wait longer
            raise ValidationError(f"Too many failed tries. Try again in {COUNTED_FOR.seconds // 60} minutes.")
        cleaned = super().clean()
        FailedLogin.objects.filter(address=address).delete()
        return cleaned
