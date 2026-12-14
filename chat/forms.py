from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from .models import AccountLifecycle


def _validate_unique_email(email, exclude_pk=None):
    """Normalize email and ensure no other user uses it."""
    normalized = email.strip().lower()
    qs = User.objects.filter(email__iexact=normalized)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if qs.exists():
        raise forms.ValidationError("This email is already registered.")
    return normalized


class RegisterForm(UserCreationForm):

    email = forms.EmailField(required=True)

    class Meta:
        model = User

        fields = [
            "username",
            "email",
            "password1",
            "password2",
        ]

    def clean_email(self):
        return _validate_unique_email(self.cleaned_data["email"])


class AdminUserEditForm(forms.ModelForm):

    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={"class": "admin-input"}),
    )

    class Meta:
        model = User
        fields = [
            "username",
            "first_name",
            "last_name",
            "email",
            "is_active",
        ]
        labels = {
            "is_active": "Active Account",
        }
        widgets = {
            "username": forms.TextInput(attrs={"class": "admin-input"}),
            "first_name": forms.TextInput(attrs={"class": "admin-input"}),
            "last_name": forms.TextInput(attrs={"class": "admin-input"}),
            "is_active": forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
        }

    def clean_email(self):
        exclude_pk = self.instance.pk if self.instance else None
        return _validate_unique_email(self.cleaned_data["email"], exclude_pk=exclude_pk)


class ProfileUpdateForm(forms.ModelForm):
    """Allow a user or admin to update their own profile details."""

    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={"class": "admin-input"}),
    )

    class Meta:
        model = User
        fields = [
            "username",
            "first_name",
            "last_name",
            "email",
        ]
        widgets = {
            "username": forms.TextInput(attrs={"class": "admin-input"}),
            "first_name": forms.TextInput(attrs={"class": "admin-input"}),
            "last_name": forms.TextInput(attrs={"class": "admin-input"}),
        }

    def clean_email(self):
        exclude_pk = self.instance.pk if self.instance else None
        return _validate_unique_email(self.cleaned_data["email"], exclude_pk=exclude_pk)


class StatusAwareAuthenticationForm(AuthenticationForm):
    def clean(self):
        try:
            return super().clean()
        except ValidationError:
            identifier = self.cleaned_data.get("username", "").strip()
            password = self.cleaned_data.get("password", "")
            user = User.objects.filter(username__iexact=identifier).first()
            if user and password and user.check_password(password):
                if AccountLifecycle.objects.filter(
                    user=user,
                    status=AccountLifecycle.Status.DELETED,
                ).exists():
                    raise ValidationError(
                        "Your account has been removed by the administrator. "
                        "Please contact the administrator for further assistance."
                    )
                if not user.is_active:
                    raise ValidationError(
                        "Your account has been blocked by the administrator. "
                        "Please contact the administrator for further assistance."
                    )
            raise
