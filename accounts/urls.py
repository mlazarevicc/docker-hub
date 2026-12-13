from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.UserLoginView.as_view(), name="login"),
    path("logout/", views.UserLogoutView.as_view(), name="logout"),
    path(
        "change-password/",
        views.RequiredPasswordChangeView.as_view(),
        name="password_change",
    ),
]
