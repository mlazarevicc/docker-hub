from django.urls import path

from .views import ExploreRepositoryListView


app_name = "explore"

urlpatterns = [
    path("", ExploreRepositoryListView.as_view(), name="list"),
]
