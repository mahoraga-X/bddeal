"""Forms for authentication, multi-role registration, seller onboarding, and profile management."""

from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password

from apps.accounts.models import Address, SellerProfile, StudentProfile, User


class CustomerRegistrationForm(forms.Form):
    full_name = forms.CharField(max_length=150)
    email = forms.EmailField(max_length=255)
    phone = forms.CharField(max_length=32, required=False)
    password = forms.CharField(widget=forms.PasswordInput)
    confirm_password = forms.CharField(widget=forms.PasswordInput)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        confirm = cleaned.get("confirm_password")
        if password and confirm and password != confirm:
            self.add_error("confirm_password", "Passwords do not match.")
        if password:
            validate_password(password)
        return cleaned


class SellerApplicationForm(forms.ModelForm):
    full_name = forms.CharField(max_length=150, required=False)
    email = forms.EmailField(max_length=255, required=False)
    password = forms.CharField(widget=forms.PasswordInput, required=False)

    class Meta:
        model = SellerProfile
        fields = ["store_name", "description"]

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request_user = user
        if not (user and user.is_authenticated):
            self.fields["full_name"].required = True
            self.fields["email"].required = True
            self.fields["password"].required = True

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip().lower()
        if (
            not (self.request_user and self.request_user.is_authenticated)
            and User.objects.filter(email=email).exists()
        ):
            raise forms.ValidationError(
                "An account with this email already exists. Sign in first to add a seller store."
            )
        return email

    def clean_password(self):
        password = self.cleaned_data.get("password")
        if password:
            validate_password(password)
        return password


class LoginForm(forms.Form):
    email = forms.EmailField(max_length=255)
    password = forms.CharField(widget=forms.PasswordInput)

    def clean(self):
        cleaned = super().clean()
        email = (cleaned.get("email") or "").strip().lower()
        password = cleaned.get("password")
        if email and password:
            user = authenticate(email=email, password=password)
            if user is None:
                raise forms.ValidationError("Invalid email or password.")
            if not user.is_active:
                raise forms.ValidationError("This account is inactive.")
            cleaned["user"] = user
        return cleaned


class ProfileUpdateForm(forms.Form):
    full_name = forms.CharField(max_length=150)
    phone = forms.CharField(max_length=32, required=False)
    notify_price_drops = forms.BooleanField(required=False)
    notify_order_updates = forms.BooleanField(required=False)
    notify_abandoned_cart = forms.BooleanField(required=False)


class AddressForm(forms.ModelForm):
    class Meta:
        model = Address
        fields = [
            "label",
            "recipient_name",
            "phone",
            "line1",
            "line2",
            "city",
            "postal_code",
            "country",
            "campus_zone",
            "is_default",
        ]


class StudentStatusRequestForm(forms.ModelForm):
    class Meta:
        model = StudentProfile
        fields = ["university_name", "university_email"]
