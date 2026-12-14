from django.urls import path

from .views import OfficialRepositoryCreateView, OfficialRepositoryListView


app_name = "official_repositories"

urlpatterns = [
    path("", OfficialRepositoryListView.as_view(), name="list"),
    path("new/", OfficialRepositoryCreateView.as_view(), name="create"),
]
