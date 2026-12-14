from decimal import Decimal
from django import forms
from django.core.exceptions import ValidationError
from django.forms import formset_factory
from .models import *
from access.models import *
from .utils import *


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_file_clean = super().clean
        if isinstance(data, (list, tuple)):
            return [single_file_clean(d, initial) for d in data]
        return [single_file_clean(data, initial)] if data else []


class StoreForm(forms.ModelForm):
    class Meta:
        model = Store
        fields = ["store", "is_active"]


class ProductCategoryForm(forms.ModelForm):
    class Meta:
        model = ProductCategory
        fields = ["category", "is_active"]


class ProductForm(forms.ModelForm):
    images = MultipleFileField(
        required=False,
        help_text="Upload up to 5 images.",
    )

    class Meta:
        model = Product
        fields = [
            "category",
            "product_name",
            "product_description",
            "unit_price",
        ]
        widgets = {
            "product_description": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_images(self):
        files = self.cleaned_data.get("images") or []
        existing_count = self.instance.images.count() if (self.instance and self.instance.pk) else 0
        total = existing_count + len(files)
        if total > ProductImage.MAX_IMAGES_PER_PRODUCT:
            raise ValidationError(
                f"Maximum of {ProductImage.MAX_IMAGES_PER_PRODUCT} images allowed per product "
                f"(currently {existing_count}, trying to add {len(files)})."
            )
        return files


class SellingPriceSCD2Form(forms.ModelForm):
    class Meta:
        model = SellingPriceSCD2
        fields = [
            "product",
            "product_selling_price",
            "valid_from",
        ]
        widgets = {
            "product": forms.Select(
                attrs={
                    "class": "w-full rounded border border-gray-300 bg-white px-3 py-2 text-sm"
                }
            ),
            "product_selling_price": forms.NumberInput(
                attrs={
                    "step": "0.01",
                    "min": "0",
                    "placeholder": "0.00",
                    "class": "w-full rounded border border-gray-300 bg-white px-3 py-2 text-sm",
                }
            ),
            "valid_from": forms.DateTimeInput(
                attrs={
                    "type": "datetime-local",
                    "class": "w-full rounded border border-gray-300 bg-white px-3 py-2 text-sm",
                },
                format="%Y-%m-%dT%H:%M",
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["valid_from"].required = False

class CostPriceSCD2Form(forms.ModelForm):
    class Meta:
        model = CostPriceSCD2
        fields = [
            "product",
            "product_cost_price",
            "valid_from",
        ]
        widgets = {
            "product": forms.Select(
                attrs={
                    "class": "w-full rounded border border-gray-300 bg-white px-3 py-2 text-sm"
                }
            ),
            "product_cost_price": forms.NumberInput(
                attrs={
                    "step": "0.01",
                    "min": "0",
                    "placeholder": "0.00",
                    "class": "w-full rounded border border-gray-300 bg-white px-3 py-2 text-sm",
                }
            ),
            "valid_from": forms.DateTimeInput(
                attrs={
                    "type": "datetime-local",
                    "class": "w-full rounded border border-gray-300 bg-white px-3 py-2 text-sm",
                },
                format="%Y-%m-%dT%H:%M",
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["valid_from"].required = False

class InventoryTransactionForm(forms.ModelForm):
    product_store = forms.ModelChoiceField(
        queryset=Store.objects.filter(is_active=True),
        required=False,
    )

    class Meta:
        model = InventoryTransaction
        fields = [
            "product",
            "product_store",
            "transaction_type",
            "quantity",
            "unit_price",
            "reference",
            "notes",
            "transaction_date",
        ]
        widgets = {
            "transaction_date": forms.DateTimeInput(
                attrs={"type": "datetime-local"},
                format="%Y-%m-%dT%H:%M",
            ),
            "notes": forms.Textarea(attrs={"rows": 2}),
            "unit_price": forms.NumberInput(
                attrs={
                    "readonly": "readonly",
                    "class": "rounded border border-gray-300 bg-gray-100 px-3 py-2 text-sm w-full cursor-not-allowed",
                }
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

        txn_type = (
            self.data.get("transaction_type")
            or self.initial.get("transaction_type")
            or getattr(self.instance, "transaction_type", None)
            or InventoryTransaction.TXN_SALES
        )
        if txn_type == InventoryTransaction.TXN_SALES:
            self.fields["unit_price"].widget.attrs["readonly"] = "readonly"
            self.fields["unit_price"].widget.attrs["class"] = (
                "rounded border border-gray-300 bg-gray-100 px-3 py-2 text-sm w-full cursor-not-allowed"
            )
        else:
            self.fields["unit_price"].widget.attrs.pop("readonly", None)
            self.fields["unit_price"].widget.attrs["class"] = (
                "rounded border border-gray-300 bg-white px-3 py-2 text-sm w-full"
            )

        if user is not None and not can_switch_stores(user):
            self.fields["product_store"].widget = forms.HiddenInput()
            self.fields["product_store"].required = False
            if user.store_id:
                self.fields["product_store"].initial = user.store_id

        selected_product = None
        if self.data.get("product"):
            selected_product = Product.objects.filter(pk=self.data.get("product")).first()
        elif self.initial.get("product"):
            raw_prod = self.initial.get("product")
            selected_product = raw_prod if isinstance(raw_prod, Product) else Product.objects.filter(pk=raw_prod).first()

        if txn_type == InventoryTransaction.TXN_SALES and selected_product:
            self.fields["unit_price"].initial = get_active_selling_price(
                product=selected_product,
                current_only=True,
            )


class InvoiceHeaderForm(forms.ModelForm):
    class Meta:
        model = Invoice
        fields = [
            "customer_name",
            "customer_phone",
            "customer_email",
            "store",
            "invoice_date",
            "notes",
        ]
        widgets = {
            "invoice_date": forms.DateTimeInput(attrs={"type": "datetime-local"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None and getattr(user, "store", None):
            self.fields["store"].initial = user.store


class InvoiceLineItemForm(forms.Form):
    product = forms.ModelChoiceField(
        queryset=Product.objects.none(),
        required=False,
    )
    quantity = forms.DecimalField(
        max_digits=12,
        decimal_places=3,
        min_value=Decimal("0.001"),
        required=False,
    )
    unit_price = forms.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        initial=Decimal("0.00"),
        widget=forms.NumberInput(
            attrs={
                "readonly": "readonly",
                "tabindex": "-1",
            }
        ),
    )
    discount = forms.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        initial=Decimal("0.00"),
        widget=forms.NumberInput(
            attrs={
                "step": "0.01",
                "min": "0.00",
                "placeholder": "0.00",
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.all()


InvoiceLineFormSet = formset_factory(
    InvoiceLineItemForm,
    extra=1,
    can_delete=True,
)