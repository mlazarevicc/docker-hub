from urllib.parse import urlsplit

from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse


class PasswordChangeRequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.password_change_url = reverse("accounts:password_change")
        self.logout_url = reverse("accounts:logout")
        self.static_url = urlsplit(settings.STATIC_URL).path

    def __call__(self, request):
        user = getattr(request, "user", None)
        if (
            user
            and user.is_authenticated
            and user.must_change_password
            and request.path_info not in (self.password_change_url, self.logout_url)
            and not (
                self.static_url and request.path_info.startswith(self.static_url)
            )
        ):
            return redirect("accounts:password_change")
        return self.get_response(request)
