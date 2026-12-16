from django.urls import path

from .views import (
    RepositoryCreateView,
    StarRepositoryView,
    UnstarRepositoryView,
)


app_name = "repositories"

urlpatterns = [
    path("new/", RepositoryCreateView.as_view(), name="create"),
    path("<int:pk>/star/", StarRepositoryView.as_view(), name="star"),
    path("<int:pk>/unstar/", UnstarRepositoryView.as_view(), name="unstar"),
]
