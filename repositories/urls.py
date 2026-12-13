from django.urls import path

from .views import RepositoryCreateView


app_name = "repositories"

urlpatterns = [
    path("new/", RepositoryCreateView.as_view(), name="create"),
]
