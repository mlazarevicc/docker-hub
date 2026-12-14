from datetime import timezone

RESULTS_PER_PAGE = 25


def build_log_search_query(filters):
    filter_clauses = []
    date_range = {}

    after = filters.get("after")
    before = filters.get("before")
    if after:
        date_range["gte"] = after.astimezone(timezone.utc).isoformat()
    if before:
        date_range["lte"] = before.astimezone(timezone.utc).isoformat()
    if date_range:
        filter_clauses.append({"range": {"timestamp": date_range}})

    level = filters.get("level")
    if level:
        filter_clauses.append({"term": {"level": level.upper()}})

    must_clauses = []
    message = filters.get("message")
    if message:
        must_clauses.append({"match_phrase": {"message": message}})

    if not filter_clauses and not must_clauses:
        query = {"match_all": {}}
    else:
        query = {"bool": {}}
        if filter_clauses:
            query["bool"]["filter"] = filter_clauses
        if must_clauses:
            query["bool"]["must"] = must_clauses

    return query
