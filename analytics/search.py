from datetime import timezone

from .query_parser import Criterion, Logical, Negation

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

    expression = filters.get("query")
    if expression is not None:
        must_clauses.append(build_logical_query(expression))

    if not filter_clauses and not must_clauses:
        query = {"match_all": {}}
    else:
        query = {"bool": {}}
        if filter_clauses:
            query["bool"]["filter"] = filter_clauses
        if must_clauses:
            query["bool"]["must"] = must_clauses

    return query


def build_logical_query(expression):
    """Translate a parsed Analytics expression into an Elasticsearch query."""
    if isinstance(expression, Criterion):
        if expression.field == "level":
            return {"term": {"level": expression.value.upper()}}
        if expression.field == "message":
            return {"match_phrase": {"message": expression.value}}

        comparison = "lt" if expression.operator == "before" else "gt"
        return {
            "range": {
                "timestamp": {
                    comparison: expression.value.astimezone(timezone.utc).isoformat()
                }
            }
        }

    if isinstance(expression, Logical):
        clauses = [
            build_logical_query(expression.left),
            build_logical_query(expression.right),
        ]
        if expression.operator == "AND":
            return {"bool": {"must": clauses}}
        return {"bool": {"should": clauses, "minimum_should_match": 1}}

    if isinstance(expression, Negation):
        return {"bool": {"must_not": [build_logical_query(expression.operand)]}}

    raise TypeError(
        f"Unsupported logical query expression: {type(expression).__name__}"
    )
