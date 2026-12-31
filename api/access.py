"""Who may read the API, and so the dashboard, which draws nothing but what the API says: a user of the admin
site who may view trackers there. The users, their passwords and their permissions are the admin's own, and so
is the login page, with its limit on failed tries (chat/login.py): the dashboard sends the browser there."""
from django.contrib.auth import SESSION_KEY, get_user
from django.http import HttpRequest
from django.utils import timezone
from ninja.errors import HttpError

PERMISSION = "core.view_tracker"
RENEWED_ON = "renewed_on"


def _may_read(user) -> bool:
    return user.is_active and user.is_staff and user.has_perm(PERMISSION)


def signed_in(request) -> bool:
    """The API's check on every request: False is answered 401, and the dashboard goes to the login. A user who is
    signed in and may not read gets 403 instead: a second login would not help."""
    if not request.user.is_authenticated:
        return False
    if not _may_read(request.user):
        raise HttpError(403, "This user may not view trackers. The permission is given in the admin site.")
    # Written once a day, which moves the session's end: a screen in daily use is never asked to sign in again.
    today = timezone.localdate().isoformat()
    if request.session.get(RENEWED_ON) != today:
        request.session[RENEWED_ON] = today
    return True


def still_signed_in(request) -> bool:
    """The same, looked up again: for the stream, which stays open long after its request was checked."""
    now = HttpRequest()
    now.session = type(request.session)(request.session.session_key)
    return SESSION_KEY in now.session and _may_read(get_user(now))
