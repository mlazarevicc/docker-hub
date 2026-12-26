from django.urls import path

from .views import (
    RepositoryCreateView,
    RepositoryDetailView,
    RepositoryEditView,
    RepositoryListView,
    StarRepositoryView,
    UnstarRepositoryView,
)


app_name = "repositories"

urlpatterns = [
    path("", RepositoryListView.as_view(), name="list"),
    path("new/", RepositoryCreateView.as_view(), name="create"),
    path("<int:pk>/star/", StarRepositoryView.as_view(), name="star"),
    path("<int:pk>/unstar/", UnstarRepositoryView.as_view(), name="unstar"),
    path(
        "<str:owner>/<str:name>/edit/",
        RepositoryEditView.as_view(),
        name="edit",
    ),
    path(
        "<str:name>/edit/",
        RepositoryEditView.as_view(),
        name="official_edit",
    ),
    path(
        "<str:owner>/<str:name>/",
        RepositoryDetailView.as_view(),
        name="detail",
    ),
    path(
        "<str:name>/",
        RepositoryDetailView.as_view(),
        name="official_detail",
    ),
]
