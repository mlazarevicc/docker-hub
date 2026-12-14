"""Pure-Python parser for the Analytics log query language."""

from dataclasses import dataclass
from datetime import datetime, timezone
import re


MAX_QUERY_LENGTH = 4096
MAX_NESTING_DEPTH = 32

_TOKEN_PATTERN = re.compile(
    r"""
    (?P<space>\s+)
    |(?P<lparen>\()
    |(?P<rparen>\))
    |(?P<equals>=)
    |(?P<quoted>"(?:\\.|[^"\\])*")
    |(?P<atom>[^\s()=]+)
    """,
    re.VERBOSE,
)
_TIMESTAMP_PATTERN = re.compile(
    r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}"
    r"(?::\d{2}(?:\.\d{1,6})?)?"
    r"(?:[Zz]|[+-]\d{2}:\d{2})?"
)


class QuerySyntaxError(ValueError):
    """Query syntax error with a zero-based source position."""

    def __init__(self, message, position):
        self.message = message
        self.position = position
        super().__init__(f"{message} at position {position}.")


@dataclass(frozen=True)
class Criterion:
    field: str
    operator: str
    value: str | datetime
    position: int


@dataclass(frozen=True)
class Logical:
    operator: str
    left: "Expression"
    right: "Expression"


@dataclass(frozen=True)
class Negation:
    operand: "Expression"


Expression = Criterion | Logical | Negation


@dataclass(frozen=True)
class _Token:
    kind: str
    value: str
    position: int


def _tokenize(query):
    tokens = []
    position = 0
    while position < len(query):
        match = _TOKEN_PATTERN.match(query, position)
        if match is None:
            raise QuerySyntaxError("Unexpected character", position)

        kind = match.lastgroup
        value = match.group()
        if kind == "atom" and value.startswith('"'):
            raise QuerySyntaxError("Unterminated quoted phrase", position)
        if kind != "space":
            tokens.append(_Token(kind, value, position))
        position = match.end()

    return tokens


class _Parser:
    def __init__(self, tokens, query_length):
        self.tokens = tokens
        self.query_length = query_length
        self.index = 0

    def parse(self):
        expression = self._parse_or(0)
        if self._current() is not None:
            token = self._current()
            if token.kind == "rparen":
                self._error("Unbalanced closing parenthesis", token.position)
            self._error(f"Unexpected token {token.value!r}", token.position)
        return expression

    def _parse_or(self, depth):
        expression = self._parse_and(depth)
        while self._is_keyword("OR"):
            self._advance()
            right = self._parse_and(depth)
            expression = Logical("OR", expression, right)
        return expression

    def _parse_and(self, depth):
        expression = self._parse_unary(depth)
        while self._is_keyword("AND"):
            self._advance()
            right = self._parse_unary(depth)
            expression = Logical("AND", expression, right)
        return expression

    def _parse_unary(self, depth):
        token = self._current()
        if token is None:
            self._error("Expected a criterion", self.query_length)

        if self._is_keyword("NOT"):
            self._advance()
            if self._current() is None:
                self._error("Expected a criterion after NOT", self.query_length)
            return Negation(self._parse_unary(depth))

        if token.kind == "lparen":
            if depth >= MAX_NESTING_DEPTH:
                self._error(
                    f"Parenthesis nesting exceeds the limit of {MAX_NESTING_DEPTH}",
                    token.position,
                )
            self._advance()
            current = self._current()
            if current is None:
                self._error("Unbalanced opening parenthesis", self.query_length)
            if current.kind == "rparen":
                self._error("Expected an expression inside parentheses", self._current().position)
            expression = self._parse_or(depth + 1)
            closing = self._current()
            if closing is None or closing.kind != "rparen":
                self._error("Unbalanced opening parenthesis", self.query_length)
            self._advance()
            return expression

        if token.kind == "rparen":
            self._error("Unbalanced closing parenthesis", token.position)
        if token.kind != "atom":
            self._error("Expected a criterion", token.position)
        return self._parse_criterion()

    def _parse_criterion(self):
        field_token = self._advance()
        field = field_token.value.lower()
        if field not in {"level", "message", "date"}:
            self._error(f"Unknown field {field_token.value!r}", field_token.position)

        operator_token = self._current()
        if operator_token is None:
            self._error("Expected an operator and value", self.query_length)
        if field == "level":
            if operator_token.kind != "equals":
                self._error("Expected '=' after level", operator_token.position)
            self._advance()
            operator = "equals"
        elif field == "message":
            if operator_token.kind != "atom" or operator_token.value.lower() != "contains":
                self._error("Expected 'contains' after message", operator_token.position)
            self._advance()
            operator = "contains"
        else:
            if operator_token.kind != "atom" or operator_token.value.lower() not in {
                "before",
                "after",
            }:
                self._error("Expected 'before' or 'after' after date", operator_token.position)
            operator = operator_token.value.lower()
            self._advance()

        value_token = self._current()
        if value_token is None or value_token.kind in {"lparen", "rparen", "equals"}:
            position = self.query_length if value_token is None else value_token.position
            self._error("Expected a value", position)
        if value_token.kind == "atom" and value_token.value.upper() in {
            "AND",
            "OR",
        }:
            self._error("Expected a value", value_token.position)
        if value_token.kind not in {"atom", "quoted"}:
            self._error("Expected a value", value_token.position)
        self._advance()

        value = self._unquote(value_token)
        if not value:
            self._error("Value cannot be empty", value_token.position)

        if field == "date":
            value = self._parse_timestamp(value, value_token.position)
        elif field == "level":
            if value_token.kind == "quoted":
                self._error("Level values must not be quoted", value_token.position)
            value = value.lower()
        elif operator == "contains" and value_token.kind == "atom":
            if any(character.isspace() for character in value):
                self._error("Unquoted message values must be a single word", value_token.position)

        return Criterion(field, operator, value, field_token.position)

    def _parse_timestamp(self, value, position):
        if not _TIMESTAMP_PATTERN.fullmatch(value):
            self._error("Date value must be an ISO 8601 timestamp", position)
        normalized = value[:-1] + "+00:00" if value[-1:].lower() == "z" else value
        try:
            timestamp = datetime.fromisoformat(normalized)
        except ValueError:
            self._error("Invalid ISO 8601 timestamp", position)
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return timestamp.astimezone(timezone.utc)

    @staticmethod
    def _unquote(token):
        if token.kind != "quoted":
            return token.value
        value = token.value[1:-1]
        return re.sub(r"\\([\\\"])", r"\1", value)

    def _is_keyword(self, keyword):
        token = self._current()
        return (
            token is not None
            and token.kind == "atom"
            and token.value.upper() == keyword
        )

    def _current(self):
        if self.index >= len(self.tokens):
            return None
        return self.tokens[self.index]

    def _advance(self):
        token = self._current()
        self.index += 1
        return token

    @staticmethod
    def _error(message, position):
        raise QuerySyntaxError(message, position)


def parse_query(query):
    """Parse a query into immutable nodes; return None for an empty query.

    Query keywords and field names are case-insensitive. Level values are
    normalized to lowercase. Naive ISO 8601 timestamps are interpreted as UTC;
    timezone-aware timestamps are converted to UTC.
    """
    if not isinstance(query, str):
        raise TypeError("query must be a string")
    if len(query) > MAX_QUERY_LENGTH:
        raise QuerySyntaxError(
            f"Query exceeds the {MAX_QUERY_LENGTH}-character limit",
            MAX_QUERY_LENGTH,
        )
    if not query.strip():
        return None
    return _Parser(_tokenize(query), len(query)).parse()
