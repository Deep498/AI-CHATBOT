
from django.conf import settings
from django.contrib.auth import SESSION_KEY, logout
from django.contrib import messages
from django.contrib.auth import get_user_model

from .models import AccountLifecycle


class ServerRestartLogoutMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        session_user_id = request.session.get(SESSION_KEY)

        if request.user.is_authenticated:

            session_id = request.session.get(
                "server_session_id"
            )

            if not request.user.is_active:
                status = AccountLifecycle.objects.filter(
                    user=request.user
                ).values_list("status", flat=True).first()
                logout(request)
                if status == AccountLifecycle.Status.DELETED:
                    messages.error(
                        request,
                        "Your account has been removed by the administrator. "
                        "Please contact the administrator for further assistance.",
                    )
                else:
                    messages.error(
                        request,
                        "Your account has been blocked by the administrator. "
                        "Please contact the administrator for further assistance.",
                    )
            elif session_id != settings.SERVER_SESSION_ID:
                logout(request)
        elif session_user_id and get_user_model().objects.filter(
            pk=session_user_id,
            is_active=False,
        ).exists():
            status = AccountLifecycle.objects.filter(
                user_id=session_user_id
            ).values_list("status", flat=True).first()
            logout(request)
            if status == AccountLifecycle.Status.DELETED:
                messages.error(
                    request,
                    "Your account has been removed by the administrator. "
                    "Please contact the administrator for further assistance.",
                )
            else:
                messages.error(
                    request,
                    "Your account has been blocked by the administrator. "
                    "Please contact the administrator for further assistance.",
                )

        response = self.get_response(request)

        if request.user.is_authenticated:

            request.session["server_session_id"] = (
                settings.SERVER_SESSION_ID
            )

        return response
