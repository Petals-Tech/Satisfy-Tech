from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils.html import format_html

User = get_user_model()


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    model = User

    list_display = (
        "email",
        "staff_id",
        "first_name",
        "last_name",
        "store",
        "grade",
        "status",
        "is_active",
        "is_staff",
    )
    list_filter = (
        "status",
        "grade",
        "store",
        "is_active",
        "is_staff",
        "is_superuser",
        "can_switch_stores",
    )
    search_fields = (
        "email",
        "staff_id",
        "first_name",
        "last_name",
        "NIN",
        "phone_number",
    )
    ordering = ("email",)
    readonly_fields = ("staff_id", "last_login", "date_joined", "profile_pic_preview")

    fieldsets = (
        (
            "Authentication & Account",
            {
                "fields": ("email", "password", "staff_id", "is_active", "last_login", "date_joined"),
            },
        ),
        (
            "Personal Information",
            {
                "fields": (
                    "first_name",
                    "last_name",
                    "gender",
                    "dob",
                    "NIN",
                    "phone_number",
                    "address",
                    "profile_pic",
                    "profile_pic_preview",
                ),
            },
        ),
        (
            "Employment & Store Assignment",
            {
                "fields": (
                    "grade",
                    "status",
                    "hire_date",
                    "exit_date",
                    "store",
                    "can_switch_stores",
                ),
            },
        ),
        (
            "Module & Staff Permissions",
            {
                "fields": (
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
                ),
            },
        ),
        (
            "Django Admin & Groups",
            {
                "fields": ("is_staff", "is_superuser", "groups", "user_permissions"),
            },
        ),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "first_name",
                    "last_name",
                    "password1",
                    "password2",
                    "store",
                    "grade",
                    "status",
                    "is_active",
                    "is_staff",
                ),
            },
        ),
    )

    filter_horizontal = ("groups", "user_permissions")

    @admin.display(description="Profile Preview")
    def profile_pic_preview(self, obj):
        if obj.profile_pic:
            return format_html(
                '<img src="{}" style="max-height: 90px; border-radius: 6px;" />',
                obj.profile_pic.url,
            )
        return "No image"