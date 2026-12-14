import unittest
from datetime import datetime, timezone

from analytics.query_parser import (
    MAX_NESTING_DEPTH,
    MAX_QUERY_LENGTH,
    Criterion,
    Logical,
    Negation,
    QuerySyntaxError,
    parse_query,
)


class QueryParserTests(unittest.TestCase):
    def test_empty_query_returns_none(self):
        self.assertIsNone(parse_query(""))
        self.assertIsNone(parse_query(" \t\n"))

    def test_parses_specification_example(self):
        expression = parse_query(
            '(level = warning OR level = error) AND '
            'message contains "error occured"'
        )

        self.assertEqual(
            expression,
            Logical(
                "AND",
                Logical(
                    "OR",
                    Criterion("level", "equals", "warning", 1),
                    Criterion("level", "equals", "error", 20),
                ),
                Criterion("message", "contains", "error occured", 39),
            ),
        )

    def test_not_then_and_then_or_precedence(self):
        expression = parse_query(
            "NOT level = info OR NOT level = warning AND message contains timeout"
        )

        self.assertEqual(
            expression,
            Logical(
                "OR",
                Negation(Criterion("level", "equals", "info", 4)),
                Logical(
                    "AND",
                    Negation(Criterion("level", "equals", "warning", 24)),
                    Criterion("message", "contains", "timeout", 44),
                ),
            ),
        )

    def test_nested_parentheses_and_repeated_negation(self):
        expression = parse_query(
            "NOT ((level = error OR message contains timeout) AND NOT date after "
            "2026-01-02T03:04:05Z)"
        )

        self.assertIsInstance(expression, Negation)
        self.assertIsInstance(expression.operand, Logical)
        self.assertEqual(expression.operand.operator, "AND")
        self.assertIsInstance(expression.operand.right, Negation)
        self.assertEqual(
            expression.operand.right.operand.value,
            datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        )

    def test_keywords_and_field_names_are_case_insensitive(self):
        expression = parse_query("LeVeL = WARNING aNd MeSsAgE CoNtAiNs timeout")

        self.assertEqual(
            expression,
            Logical(
                "AND",
                Criterion("level", "equals", "warning", 0),
                Criterion("message", "contains", "timeout", 20),
            ),
        )

    def test_quoted_phrase_supports_escaped_quotes_and_backslashes(self):
        expression = parse_query(r'message contains "a \"quoted\" \\ path"')

        self.assertEqual(
            expression.value,
            'a "quoted" \\ path',
        )

    def test_unquoted_message_values_are_single_words(self):
        self.assertEqual(
            parse_query("message contains timeout").value,
            "timeout",
        )
        with self.assertRaises(QuerySyntaxError) as error:
            parse_query("message contains two words")
        self.assertIn("Unexpected token", str(error.exception))
        self.assertIn("position", str(error.exception))

    def test_naive_timestamp_is_utc_and_offset_timestamp_is_converted(self):
        naive = parse_query("date before 2026-03-04T05:06:07").value
        offset = parse_query("date after 2026-03-04T07:06:07+02:00").value

        expected = datetime(2026, 3, 4, 5, 6, 7, tzinfo=timezone.utc)
        self.assertEqual(naive, expected)
        self.assertEqual(offset, expected)

    def test_z_timestamp_is_accepted(self):
        timestamp = parse_query("date before 2026-03-04T05:06:07.123Z").value

        self.assertEqual(
            timestamp,
            datetime(2026, 3, 4, 5, 6, 7, 123000, tzinfo=timezone.utc),
        )

    def assert_syntax_error(self, query, message, position):
        with self.assertRaises(QuerySyntaxError) as error:
            parse_query(query)
        self.assertIn(message, str(error.exception))
        self.assertEqual(error.exception.position, position)
        self.assertIn(f"position {position}", str(error.exception))

    def test_unbalanced_parentheses_report_positions(self):
        self.assert_syntax_error(")level = error", "closing parenthesis", 0)
        self.assert_syntax_error("(level = error", "opening parenthesis", 14)
        self.assert_syntax_error("(", "opening parenthesis", 1)

    def test_missing_values_report_positions(self):
        self.assert_syntax_error("level =", "value", 7)
        self.assert_syntax_error("message contains", "value", 16)
        self.assert_syntax_error("date before OR level = error", "value", 12)

    def test_unknown_fields_report_field_position(self):
        self.assert_syntax_error("severity = error", "Unknown field", 0)

    def test_invalid_operators_report_position(self):
        self.assert_syntax_error("level contains error", "Expected '='", 6)
        self.assert_syntax_error("message = error", "Expected 'contains'", 8)
        self.assert_syntax_error("date = 2026-01-01T00:00:00Z", "Expected 'before'", 5)

    def test_invalid_and_unterminated_quotes_report_position(self):
        self.assert_syntax_error('message contains ""', "Value cannot be empty", 17)
        self.assert_syntax_error('message contains "unfinished', "Unterminated", 17)

    def test_invalid_timestamp_reports_value_position(self):
        self.assert_syntax_error(
            "date before 2026-99-99T25:00:00Z",
            "Invalid ISO 8601 timestamp",
            12,
        )
        self.assert_syntax_error("date after yesterday", "ISO 8601", 11)

    def test_missing_boolean_operand_is_reported(self):
        self.assert_syntax_error("level = error AND", "Expected a criterion", 17)
        self.assert_syntax_error("NOT", "after NOT", 3)

    def test_query_length_is_bounded(self):
        query = " " * (MAX_QUERY_LENGTH + 1)

        self.assert_syntax_error(query, "character limit", MAX_QUERY_LENGTH)

    def test_parenthesis_nesting_is_bounded(self):
        query = "(" * (MAX_NESTING_DEPTH + 1) + "level = error" + ")" * (
            MAX_NESTING_DEPTH + 1
        )

        self.assert_syntax_error(query, "nesting exceeds", MAX_NESTING_DEPTH)


if __name__ == "__main__":
    unittest.main()
