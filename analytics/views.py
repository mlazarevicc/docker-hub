from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Page, Paginator
from django.shortcuts import render
from elasticsearch import Elasticsearch
from elasticsearch.exceptions import ApiError, TransportError

from .forms import LogSearchForm
from .search import RESULTS_PER_PAGE, build_log_search_query


MAX_RESULT_WINDOW = 10_000
MAX_PAGE = MAX_RESULT_WINDOW // RESULTS_PER_PAGE


@login_required
def log_search(request):
    if not request.user.is_admin_role:
        raise PermissionDenied

    form = LogSearchForm(request.GET)
    results_page = None
    search_error = None

    if form.is_valid():
        try:
            results_page = _search_logs(request, form.cleaned_data)
        except (ApiError, TransportError, OSError):
            search_error = (
                "Log search is temporarily unavailable. Please try again later."
            )

    query_parameters = request.GET.copy()
    query_parameters.pop("page", None)
    return render(
        request,
        "analytics/log_search.html",
        {
            "form": form,
            "page_obj": results_page,
            "search_error": search_error,
            "filters_query": query_parameters.urlencode(),
        },
    )


def _search_logs(request, filters):
    requested_page = request.GET.get("page", "1")
    try:
        search_page_number = max(1, min(int(requested_page), MAX_PAGE))
    except (TypeError, ValueError):
        search_page_number = 1

    client = Elasticsearch(
        settings.ELASTICSEARCH_URL,
        request_timeout=5,
        max_retries=0,
    )
    try:
        response = _run_search(
            client,
            filters,
            (search_page_number - 1) * RESULTS_PER_PAGE,
        )
        hits = response["hits"]
        total = hits["total"]
        total_count = total if isinstance(total, int) else total["value"]
        paginator = Paginator(range(total_count), RESULTS_PER_PAGE)
        page_number = paginator.get_page(requested_page).number
        if page_number != search_page_number:
            response = _run_search(
                client,
                filters,
                (page_number - 1) * RESULTS_PER_PAGE,
            )
            hits = response["hits"]

        results = [
            {
                "timestamp": hit.get("_source", {}).get("timestamp"),
                "level": hit.get("_source", {}).get("level", ""),
                "message": hit.get("_source", {}).get("message", ""),
                "score": hit.get("_score"),
            }
            for hit in hits["hits"]
        ]
    finally:
        client.close()

    return Page(results, page_number, paginator)


def _run_search(client, filters, offset):
    return client.search(
        index=settings.ANALYTICS_LOG_INDEX,
        query=build_log_search_query(filters),
        sort=[
            {"_score": {"order": "desc"}},
            {"timestamp": {"order": "desc"}},
        ],
        from_=offset,
        size=RESULTS_PER_PAGE,
        track_total_hits=True,
    )
