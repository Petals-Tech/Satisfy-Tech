from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils import timezone

from .models import (
    InventoryStore,
    InventoryTransaction,
    Product,
    ProductCategory,
    ProductImage,
    ProductProperty,
    ProductSequence,
    SellingPriceSCD2,
    Store,
    TransactionSequence,
    BusinessSetting,
    CostPriceSCD2,
)

User = get_user_model()

@admin.register(BusinessSetting)
class BusinessSettingAdmin(admin.ModelAdmin):
    list_display = ("business_start_date", "updated_at")
    fields = ("business_start_date",)
    ordering = ("-id",)


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = ("store", "is_active", "created_by", "created_date", "approved_by", "approved_date")
    list_filter = ("is_active", "created_date")
    search_fields = ("store",)
    readonly_fields = ("created_date", "approved_date")
    actions = ["approve_stores"]

    def save_model(self, request, obj, form, change):
        if not change and not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    @admin.action(description="Approve selected stores")
    def approve_stores(self, request, queryset):
        queryset.update(approved_by=request.user, approved_date=timezone.now())


@admin.register(ProductCategory)
class ProductCategoryAdmin(admin.ModelAdmin):
    list_display = ("category", "created_by", "created_date", "approved_by", "approved_date")
    list_filter = ("created_date",)
    search_fields = ("category",)
    readonly_fields = ("created_date", "approved_date")
    actions = ["approve_categories"]

    def save_model(self, request, obj, form, change):
        if not change and not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    @admin.action(description="Approve selected categories")
    def approve_categories(self, request, queryset):
        queryset.update(approved_by=request.user, approved_date=timezone.now())


class ProductPropertyInline(admin.TabularInline):
    model = ProductProperty
    extra = 1


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1
    max_num = ProductImage.MAX_IMAGES_PER_PRODUCT
    readonly_fields = ("uploaded_at",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "product_id",
        "product_name",
        "category",
        "unit_price",
        "created_by",
        "approved_by",
    )
    list_filter = ("category", "created_date")
    search_fields = ("product_id", "product_name", "product_description")
    readonly_fields = ("product_id", "created_date", "approved_date")
    inlines = [ProductPropertyInline, ProductImageInline]
    actions = ["approve_products"]

    def save_model(self, request, obj, form, change):
        if not change and not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    @admin.action(description="Approve selected products")
    def approve_products(self, request, queryset):
        queryset.update(approved_by=request.user, approved_date=timezone.now())

@admin.register(CostPriceSCD2)
class CostPriceSCD2Admin(admin.ModelAdmin):
    list_display = (
        "product",
        "product_cost_price",
        "valid_from",
        "valid_to",
        "is_current",
        "is_active",
        "created_by",
        "closed_by",
    )
    list_filter = ("is_current", "is_active", "product__category")
    search_fields = ("product__product_id", "product__product_name")
    date_hierarchy = "valid_from"
    ordering = ("-valid_from", "-id")
    readonly_fields = ("created_date", "approved_date", "closed_date")

    fieldsets = (
        (
            "Product & Cost Pricing",
            {
                "fields": ("product", "product_cost_price"),
            },
        ),
        (
            "SCD Type 2 Validity Window",
            {
                "fields": ("valid_from", "valid_to", "is_current", "is_active"),
            },
        ),
        (
            "Audit Trail",
            {
                "fields": (
                    "created_by",
                    "approved_by",
                    "closed_by",
                    "created_date",
                    "approved_date",
                    "closed_date",
                ),
            },
        ),
    )

    def save_model(self, request, obj, form, change):
        if not obj.created_by and request.user.is_authenticated:
            obj.created_by = request.user
        if not obj.approved_by and request.user.is_authenticated:
            obj.approved_by = request.user
        super().save_model(request, obj, form, change)

@admin.register(SellingPriceSCD2)
class SellingPriceSCD2Admin(admin.ModelAdmin):
    list_display = (
        "product",
        "product_selling_price",
        "is_current",
        "is_active",
        "valid_from",
        "valid_to",
        "created_by",
    )
    list_filter = (
        "is_current",
        "is_active",
        "valid_from",
    )
    search_fields = (
        "product__product_id",
        "product__product_name",
    )
    ordering = ("-valid_from", "-id")

@admin.register(InventoryTransaction)
class InventoryTransactionAdmin(admin.ModelAdmin):
    list_display = (
        "transaction_id",
        "product_store",
        "product",
        "transaction_type",
        "quantity",
        "unit_price",
        "transaction_date",
        "created_by",
    )
    list_filter = ("product_store", "transaction_type", "transaction_date")
    search_fields = ("transaction_id", "product__product_id", "product__product_name", "reference")
    readonly_fields = ("transaction_id",)

    def save_model(self, request, obj, form, change):
        if not change and not obj.created_by_id:
            obj.created_by = request.user
        if not obj.product_store_id and getattr(request.user, "store_id", None):
            obj.product_store = request.user.store
        super().save_model(request, obj, form, change)


@admin.register(InventoryStore)
class InventoryStoreAdmin(admin.ModelAdmin):
    list_display = ("product_store", "product", "balance", "updated_at")
    list_filter = ("product_store", "product__category")
    search_fields = ("product__product_id", "product__product_name", "product_store__store")
    readonly_fields = ("updated_at",)
    actions = ["recalculate_balances"]

    @admin.action(description="Recalculate balance from transaction history")
    def recalculate_balances(self, request, queryset):
        for stock_row in queryset:
            stock_row.recalculate_from_history()


@admin.register(ProductSequence)
class ProductSequenceAdmin(admin.ModelAdmin):
    list_display = ("prefix", "last_number")
    search_fields = ("prefix",)


@admin.register(TransactionSequence)
class TransactionSequenceAdmin(admin.ModelAdmin):
    list_display = ("key", "last_number")
    search_fields = ("key",)


