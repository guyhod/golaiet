"""A browser with the admin signed in: what the API answers."""
from django.contrib.auth import get_user_model
from django.test import Client


def signed_in() -> Client:
    users = get_user_model().objects
    client = Client()
    client.force_login(users.filter(username="reader").first() or users.create_superuser("reader"))
    return client
