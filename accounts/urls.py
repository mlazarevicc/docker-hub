from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.UserLoginView.as_view(), name="login"),
    path("logout/", views.UserLogoutView.as_view(), name="logout"),
    path("register/", views.UserRegistrationView.as_view(), name="register"),
    path("profile/", views.UserProfileView.as_view(), name="profile"),
    path(
        "administrators/",
        views.AdministratorManagementView.as_view(),
        name="administrator_management",
    ),
    path("users/", views.RegularUserListView.as_view(), name="user_directory"),
    path(
        "users/<int:pk>/badge/",
        views.UserBadgeUpdateView.as_view(),
        name="badge_update",
    ),
    path(
        "change-password/",
        views.RequiredPasswordChangeView.as_view(),
        name="password_change",
    ),
]
