"""Who may read the API, and so the dashboard, which draws nothing but what the API says: a user of the admin
site who may view trackers there. The users, their passwords and their permissions are the admin's own, and so
is the login page, with its limit on failed tries (chat/login.py): the dashboard sends the browser there."""
from django.contrib.auth import SESSION_KEY, get_user
from django.http import HttpRequest
from django.utils import timezone
from ninja.errors import HttpError
from ninja.utils import check_csrf

PERMISSION = "core.view_tracker"
WRITE_PERMISSION = "core.add_observation"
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
    # A login lasts SESSION_COOKIE_AGE (30 days) from the last time its session was saved. Saving it on the first read
    # of each day starts the 30 days again, so a screen in use is never asked to sign in again.
    today = timezone.localdate().isoformat()
    if request.session.get(RENEWED_ON) != today:
        request.session[RENEWED_ON] = today
    return True


def still_signed_in(request) -> bool:
    """The same, looked up again: for the stream, which stays open long after its request was checked."""
    # The stream's own request keeps the user as he was when it connected. Django reads a user from a request,
    # so an empty one with the same session makes it read the session and the user from the database again.
    fresh_request = HttpRequest()
    fresh_request.session = type(request.session)(request.session.session_key)
    return SESSION_KEY in fresh_request.session and _may_read(get_user(fresh_request))


def may_write(request) -> None:
    """Asked by a route that records something, beside signed_in, which every route has. The request must come from
    the dashboard itself (ninja leaves Django's check of that out), and the user must be one who may add observations."""
    if check_csrf(request) is not None:
        raise HttpError(403, "This request did not come from the dashboard. Load the page again.")
    if not request.user.has_perm(WRITE_PERMISSION):
        raise HttpError(403, "This user may read and not record. The permission, to add observations, is given in the admin site.")
