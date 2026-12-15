from django.db.models import Count, Exists, OuterRef
from django.views.generic import ListView

from repositories.models import Repository, Star, Visibility


class ExploreRepositoryListView(ListView):
    context_object_name = "repositories"
    template_name = "repositories/explore.html"

    def get_queryset(self):
        repositories = (
            Repository.objects.filter(visibility=Visibility.PUBLIC)
            .select_related("owner")
            .annotate(star_count=Count("stars"))
        )
        if self.request.user.is_authenticated:
            repositories = repositories.annotate(
                is_starred=Exists(
                    Star.objects.filter(
                        repository_id=OuterRef("pk"),
                        user_id=self.request.user.pk,
                    )
                )
            )
        return repositories.order_by("-star_count", "name")
