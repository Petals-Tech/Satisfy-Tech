from decimal import Decimal
from django import forms
from django.contrib.auth import get_user_model
from django.urls import reverse_lazy
from django.core.exceptions import ValidationError
from django.forms import formset_factory
from .models import *
from access.models import *
from .utils import *


User = get_user_model()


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
            "category": forms.Select(
                attrs={
                    "id": "id_category",
                    "data-tomselect": "category",
                }
            ),
            "product_description": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_images(self):
        files = self.cleaned_data.get("images") or []
        existing_count = (
            self.instance.images.count() if (self.instance and self.instance.pk) else 0
        )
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

class OutTransferOrderForm(forms.ModelForm):
    class Meta:
        model = TransferOrder
        fields = ["pickup_station", "destination_station"]
        widgets = {
            "pickup_station": forms.Select(
                attrs={
                    "class": "w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-xs sm:text-sm focus:border-blue-600 focus:outline-none"
                }
            ),
            "destination_station": forms.Select(
                attrs={
                    "class": "w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-xs sm:text-sm focus:border-blue-600 focus:outline-none"
                }
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        active_stores = Store.objects.filter(is_active=True).order_by("store")
        self.fields["pickup_station"].queryset = active_stores
        self.fields["destination_station"].queryset = active_stores

        if user is not None and not can_switch_stores(user) and getattr(user, "store_id", None):
            self.fields["pickup_station"].initial = user.store_id

    def clean(self):
        cleaned_data = super().clean()
        pickup = cleaned_data.get("pickup_station")
        dest = cleaned_data.get("destination_station")
        if pickup and dest and pickup.pk == dest.pk:
            raise forms.ValidationError("Sending store and destination store cannot be the same.")
        return cleaned_data


class OutTransferItemForm(forms.Form):
    product = forms.ModelChoiceField(
        queryset=Product.objects.order_by("product_name"),
        required=True,
        widget=forms.Select(
            attrs={
                "name": "product",
                "class": "w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-xs sm:text-sm focus:border-blue-600 focus:outline-none",
            }
        ),
    )
    transfer_quantity = forms.IntegerField(
        min_value=1,
        required=True,
        widget=forms.NumberInput(
            attrs={
                "name": "transfer_quantity",
                "step": "1",
                "min": "1",
                "placeholder": "0",
                "class": "w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-xs sm:text-sm focus:border-blue-600 focus:outline-none",
            }
        ),
    )


class ReceiveTransferItemForm(forms.Form):
    received_qty = forms.IntegerField(
        min_value=0,
        required=True,
        widget=forms.NumberInput(
            attrs={
                "step": "1",
                "min": "0",
                "class": "w-24 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1.5 text-xs focus:border-blue-600 focus:outline-none",
            }
        ),
    )
    discrepancy_reason = forms.CharField(
        required=False,
        max_length=255,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Discrepancy note (optional)",
                "class": "w-44 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1.5 text-xs focus:border-blue-600 focus:outline-none",
            }
        ),
    )

class ServiceInquiryForm(forms.ModelForm):
    class Meta:
        model = ServiceInquiry
        fields = ["full_name", "contact", "service_category", "details"]


class InquiryRemarkForm(forms.ModelForm):
    class Meta:
        model = InquiryRemark
        fields = ["comment"]
        widgets = {
            "comment": forms.Textarea(
                attrs={
                    "rows": 3,
                    "placeholder": "Enter follow-up update, customer feedback, or resolution note...",
                    "class": (
                        "w-full px-4 py-2.5 rounded-xl bg-slate-50 dark:bg-slate-800 "
                        "border border-slate-200 dark:border-slate-700 text-sm "
                        "focus:outline-none focus:border-techBlue-500"
                    ),
                }
            )
        }


INPUT_CLS = (
    "w-full rounded-lg border border-slate-300 dark:border-slate-700 "
    "bg-white dark:bg-slate-800 px-3 py-2 text-sm text-slate-900 dark:text-slate-100 "
    "focus:border-blue-600 focus:outline-none"
)
CHECKBOX_CLS = (
    "h-4 w-4 rounded border-slate-300 dark:border-slate-600 "
    "text-blue-600 focus:ring-blue-500 cursor-pointer"
)


class StaffRegistrationForm(forms.ModelForm):
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": INPUT_CLS, "placeholder": "Password"}),
        label="Password",
        required=False,
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": INPUT_CLS, "placeholder": "Confirm Password"}),
        label="Confirm Password",
        required=False,
    )
    dob = forms.DateField(
        input_formats=["%Y-%m-%d", "%d/%m/%Y"],
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date", "class": INPUT_CLS},
        ),
        label="Date of Birth",
        required=False,
    )
    hire_date = forms.DateField(
        input_formats=["%Y-%m-%d", "%d/%m/%Y"],
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date", "class": INPUT_CLS},
        ),
        label="Hire Date",
        required=False,
    )
    exit_date = forms.DateField(
        input_formats=["%Y-%m-%d", "%d/%m/%Y"],
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date", "class": INPUT_CLS},
        ),
        label="Exit Date",
        required=False,
    )

    class Meta:
        model = User
        fields = [
            "email",
            "first_name",
            "last_name",
            "NIN",
            "phone_number",
            "profile_pic",
            "gender",
            "dob",
            "grade",
            "hire_date",
            "exit_date",
            "status",
            "is_active",
            "address",
            "store",
            "can_switch_stores",
            "can_access_staff_list",
            "can_access_all_stores",
            "can_access_stock_reports",
            "can_access_inventory_balance",
            "can_access_inventory_movement",
            "can_access_inventory_summary",
            "can_access_inventory_transfer",
            "can_access_inventory_history",
            "can_access_sales_invoicing",
            "can_access_customer_invoice",
            "can_access_invoice_history",
            "can_access_product_profit",
            "can_access_pricing",
            "can_access_selling_price",
            "can_access_cost_price",
            "can_access_catalog_setup",
            "can_access_product_setup",
            "can_access_product_list",
            "can_access_store_setup",
            "can_access_product_category_setup",
            "can_access_inquiries",
        ]
        widgets = {
            "email": forms.EmailInput(attrs={"class": INPUT_CLS, "placeholder": "Email Address"}),
            "first_name": forms.TextInput(attrs={"class": INPUT_CLS, "placeholder": "First Name"}),
            "last_name": forms.TextInput(attrs={"class": INPUT_CLS, "placeholder": "Last Name"}),
            "NIN": forms.TextInput(
                attrs={
                    "class": INPUT_CLS,
                    "hx-target": "#nin-error",
                    "hx-trigger": "keyup changed delay:500ms",
                    "placeholder": "11-digit NIN",
                    "maxlength": "11",
                    "pattern": r"\d{11}",
                }
            ),
            "phone_number": forms.TextInput(
                attrs={
                    "class": INPUT_CLS,
                    "hx-target": "#ph-error",
                    "hx-trigger": "keyup changed delay:500ms",
                    "maxlength": "11",
                    "pattern": r"\d{11}",
                    "placeholder": "11-digit phone number",
                }
            ),
            "profile_pic": forms.FileInput(attrs={"class": INPUT_CLS}),
            "gender": forms.Select(attrs={"class": INPUT_CLS}),
            "grade": forms.Select(attrs={"class": INPUT_CLS}),
            "status": forms.Select(attrs={"class": INPUT_CLS}),
            "store": forms.Select(attrs={"class": INPUT_CLS}),
            "address": forms.Textarea(attrs={"rows": 2, "class": INPUT_CLS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["store"].queryset = Store.objects.filter(is_active=True).order_by("store")

        for _, field_names in STAFF_PERMISSION_FIELDS:
            for name in field_names:
                if name in self.fields:
                    self.fields[name].widget = forms.CheckboxInput(attrs={"class": CHECKBOX_CLS})
        self.fields["is_active"].widget = forms.CheckboxInput(attrs={"class": CHECKBOX_CLS})

        user_id = self.instance.pk if self.instance and self.instance.pk else None
        if user_id:
            self.fields.pop("password", None)
            self.fields.pop("confirm_password", None)
        else:
            self.fields["password"].required = True
            self.fields["confirm_password"].required = True

        nin_url = reverse_lazy("inventory:check_nin")
        ph_url = reverse_lazy("inventory:check_ph")
        qs = f"?user_id={user_id}" if user_id else ""
        self.fields["NIN"].widget.attrs["hx-get"] = f"{nin_url}{qs}"
        self.fields["phone_number"].widget.attrs["hx-get"] = f"{ph_url}{qs}"

    @property
    def permission_groups(self):
        groups = []
        for group_title, field_names in STAFF_PERMISSION_FIELDS:
            bound_fields = [self[name] for name in field_names if name in self.fields]
            if bound_fields:
                groups.append((group_title, bound_fields))
        return groups

    def clean(self):
        cleaned_data = super().clean()
        if not self.instance.pk:
            password = cleaned_data.get("password")
            confirm_password = cleaned_data.get("confirm_password")
            if password and confirm_password and password != confirm_password:
                self.add_error("confirm_password", "Passwords do not match.")
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        if not self.instance.pk and self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        user.is_superuser = False
        if commit:
            user.save()
        return user