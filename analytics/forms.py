from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from .query_parser import MAX_QUERY_LENGTH, QuerySyntaxError, parse_query


LOG_LEVEL_CHOICES = (
    ("", "All levels"),
    ("DEBUG", "Debug"),
    ("INFO", "Info"),
    ("WARNING", "Warning"),
    ("ERROR", "Error"),
    ("CRITICAL", "Critical"),
)


class LogSearchForm(forms.Form):
    query = forms.CharField(
        required=False,
        max_length=MAX_QUERY_LENGTH,
        label="Logical query",
        help_text=(
            'Examples: level = warning AND message contains timeout; '
            '(level = warning OR level = error) AND '
            'message contains "error occured"'
        ),
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    after = forms.DateTimeField(
        required=False,
        label="After",
        input_formats=("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"),
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local"},
            format="%Y-%m-%dT%H:%M",
        ),
    )
    before = forms.DateTimeField(
        required=False,
        label="Before",
        input_formats=("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"),
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local"},
            format="%Y-%m-%dT%H:%M",
        ),
    )
    level = forms.ChoiceField(
        required=False,
        choices=LOG_LEVEL_CHOICES,
        label="Level",
    )
    message = forms.CharField(
        required=False,
        max_length=500,
        strip=True,
        label="Message contains",
    )

    def clean_query(self):
        try:
            return parse_query(self.cleaned_data["query"])
        except QuerySyntaxError as error:
            raise ValidationError(str(error)) from error

    def clean(self):
        cleaned_data = super().clean()
        after = cleaned_data.get("after")
        before = cleaned_data.get("before")
        if after and before and after > before:
            self.add_error("before", "Before must be later than After.")

        for field in ("after", "before"):
            value = cleaned_data.get(field)
            if value and timezone.is_naive(value):
                cleaned_data[field] = timezone.make_aware(
                    value,
                    timezone.get_current_timezone(),
                )
        return cleaned_data
