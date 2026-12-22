from django import forms

from .models import Repository


DUPLICATE_NAME_MESSAGE = "You already have a repository with this name."
OFFICIAL_DUPLICATE_NAME_MESSAGE = "An official repository with this name already exists."


class RepositoryForm(forms.ModelForm):
    class Meta:
        model = Repository
        fields = ("name", "description", "visibility")
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}
        help_texts = {"name": "Use lowercase letters, digits, hyphens, underscores, and dots."}

    def __init__(self, *args, owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.owner = owner
        self.fields["name"].strip = False

    def clean_name(self):
        name = self.cleaned_data["name"]
        if Repository.objects.filter(owner=self.instance.owner, name=name).exists():
            raise forms.ValidationError(DUPLICATE_NAME_MESSAGE)
        return name


class OfficialRepositoryForm(forms.ModelForm):
    class Meta:
        model = Repository
        fields = ("name", "description", "visibility")
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}
        help_texts = {"name": "Use lowercase letters, digits, hyphens, underscores, and dots."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.owner = None
        self.instance.is_official = True
        self.fields["name"].strip = False

    def clean_name(self):
        name = self.cleaned_data["name"]
        if Repository.objects.filter(is_official=True, name=name).exists():
            raise forms.ValidationError(OFFICIAL_DUPLICATE_NAME_MESSAGE)
        return name


class RepositorySettingsForm(forms.ModelForm):
    class Meta:
        model = Repository
        fields = ("description", "visibility")
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}
