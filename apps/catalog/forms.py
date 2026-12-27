"""Forms for seller product creation, editing, variants, and image uploads."""

import json

from django import forms

from apps.catalog.models import Category, Product
from apps.core.security import validate_uploaded_image


class SellerProductForm(forms.ModelForm):
    stock = forms.IntegerField(min_value=0, initial=1)
    attributes_json = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text='Optional JSON key-value attributes, e.g. {"brand": "BDeal", "color": "Black"}',
    )
    image = forms.ImageField(required=False)

    class Meta:
        model = Product
        fields = [
            "title",
            "category",
            "description",
            "price",
            "status",
            "is_normal",
            "is_student",
            "is_secondhand",
            "campus_zone",
            "low_stock_threshold",
        ]

    def __init__(self, *args, initial_stock=None, can_list_student: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self.can_list_student = can_list_student
        self.fields["category"].queryset = Category.objects.filter(is_active=True)
        self.fields["status"].choices = [
            (Product.Status.DRAFT, "Draft"),
            (Product.Status.PUBLISHED, "Published"),
            (Product.Status.UNPUBLISHED, "Unpublished"),
        ]
        if initial_stock is not None:
            self.fields["stock"].initial = initial_stock
        if self.instance and self.instance.pk:
            self.fields["attributes_json"].initial = json.dumps(self.instance.attributes or {})
        if not can_list_student:
            self.fields["is_student"].disabled = True
            self.fields["is_student"].help_text = "Requires verified, unexpired Student status."

    def clean_attributes_json(self):
        raw = (self.cleaned_data.get("attributes_json") or "").strip()
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise forms.ValidationError("Attributes must be valid JSON.") from exc
        if not isinstance(parsed, dict):
            raise forms.ValidationError("Attributes JSON must be an object (key/value pairs).")
        return parsed

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if image:
            validate_uploaded_image(image)
        return image

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("is_student") and not self.can_list_student:
            self.add_error(
                "is_student", "Only verified, unexpired students can list in Student Marketplace."
            )
        if not (
            cleaned.get("is_normal") or cleaned.get("is_student") or cleaned.get("is_secondhand")
        ):
            cleaned["is_normal"] = True
        return cleaned
