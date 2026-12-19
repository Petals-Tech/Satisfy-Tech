from decimal import Decimal
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone
from django.db.models import F, Q, Sum
from django.urls import reverse
from django.utils.text import slugify
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.db.models import Model 
from django.contrib.auth import get_user_model
from access.models import User
from django.core.files.base import ContentFile


User = get_user_model()

class BusinessSetting(models.Model):
    business_start_date = models.DateField(
        help_text="Earliest allowed reporting/filter date for Inventory Movement."
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Business Setting"
        verbose_name_plural = "Business Settings"

    def __str__(self):
        return f"Business Start Date: {self.business_start_date}"

    @classmethod
    def get_effective_start_date(cls, fallback_date=None):
        setting = cls.objects.order_by("-id").first()
        if setting and setting.business_start_date:
            return setting.business_start_date
        if fallback_date:
            return fallback_date
        return timezone.localdate()


class Store(models.Model):
    store = models.CharField(max_length=150, unique=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stores_created",
    )
    created_date = models.DateTimeField(auto_now_add=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stores_approved",
    )
    approved_date = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["store"]

    def __str__(self):
        return self.store


class ProductCategory(models.Model):
    category = models.CharField(max_length=120, unique=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="categories_created",
    )
    created_date = models.DateTimeField(auto_now_add=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="categories_approved",
    )
    approved_date = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["category"]
        verbose_name_plural = "Product Categories"

    def __str__(self):
        return self.category


class ProductSequence(models.Model):
    """Sequential counter per 3-letter product ID prefix (e.g., ELE -> 001, 002)."""
    prefix = models.CharField(max_length=3, unique=True)
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["prefix"]

    def __str__(self):
        return f"{self.prefix}: {self.last_number:03d}"


class TransactionSequence(models.Model):
    """Global 7-digit sequential counter for Txn0000001 style IDs."""
    key = models.CharField(max_length=32, unique=True, default="INVENTORY_TXN")
    last_number = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.key}: {self.last_number:07d}"


class Product(models.Model):
    MAX_FEATURED_PRODUCTS = 3

    category = models.ForeignKey(
        "ProductCategory",
        on_delete=models.PROTECT,
        related_name="products",
    )
    product_name = models.CharField(max_length=200, db_index=True)
    slug = models.SlugField(max_length=240, unique=True, blank=True, db_index=True)
    product_id = models.CharField(max_length=20, unique=True, blank=True, db_index=True)
    product_description = models.TextField(blank=True, null=True)
    unit_price = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )

    is_publish = models.BooleanField(default=True, db_index=True)
    is_featured = models.BooleanField(default=False, db_index=True)
    featured_order = models.PositiveIntegerField(default=0)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products_created",
    )
    created_date = models.DateTimeField(auto_now_add=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products_approved",
    )
    approved_date = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["product_id", "product_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["featured_order"],
                condition=Q(is_featured=True),
                name="unique_featured_order_when_featured",
            ),
            models.CheckConstraint(
                condition=Q(is_featured=False) | Q(featured_order__gte=1, featured_order__lte=3),
                name="featured_order_1_to_3_when_featured",
            ),
        ]

    def _build_unique_slug(self) -> str:
        base = slugify(self.product_name) or "product"
        candidate = base[:230]
        counter = 1
        while Product.objects.filter(slug=candidate).exclude(pk=self.pk).exists():
            suffix = f"-{counter}"
            candidate = f"{base[:240 - len(suffix)]}{suffix}"
            counter += 1
        return candidate

    def clean(self):
        super().clean()
        if self.is_featured:
            if not self.is_publish:
                raise ValidationError("Only published products can be featured.")
            if not (1 <= self.featured_order <= self.MAX_FEATURED_PRODUCTS):
                raise ValidationError(
                    f"Featured order must be between 1 and {self.MAX_FEATURED_PRODUCTS}."
                )

            order_conflict = Product.objects.filter(
                is_featured=True,
                featured_order=self.featured_order,
            )
            if self.pk:
                order_conflict = order_conflict.exclude(pk=self.pk)
            if order_conflict.exists():
                raise ValidationError(
                    f"Featured order #{self.featured_order} is already used by another featured product."
                )

            featured_others = Product.objects.filter(is_featured=True)
            if self.pk:
                featured_others = featured_others.exclude(pk=self.pk)
            if featured_others.count() >= self.MAX_FEATURED_PRODUCTS:
                raise ValidationError(
                    f"At most {self.MAX_FEATURED_PRODUCTS} products can be featured at a time."
                )
        else:
            self.featured_order = 0

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if not self.slug and self.product_name:
                self.slug = self._build_unique_slug()

            if not self.product_id and self.category_id:
                from .service import allocate_next_product_id

                self.product_id = allocate_next_product_id(self.category)

            if not self.is_featured:
                self.featured_order = 0

            super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("inventory:product_detail_slug", kwargs={"slug": self.slug})

    def __str__(self):
        return f"{self.product_id} - {self.product_name}"


class ProductImage(models.Model):
    MAX_IMAGES_PER_PRODUCT = 5

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = models.ImageField(upload_to="products/%Y/%m/")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        if self.product_id:
            qs = ProductImage.objects.filter(product_id=self.product_id)
            if self.pk:
                qs = qs.exclude(pk=self.pk)
            if qs.count() >= self.MAX_IMAGES_PER_PRODUCT:
                raise ValidationError(
                    f"A product can have at most {self.MAX_IMAGES_PER_PRODUCT} images."
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Image for {self.product.product_id}"

class ProductProperty(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="properties",
    )
    property_name = models.CharField(max_length=120)
    property_value = models.CharField(max_length=255)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        verbose_name_plural = "Product Properties"

    def __str__(self):
        return f"{self.product.product_id}: {self.property_name}={self.property_value}"

class CostPriceSCD2(models.Model):
    """
    Slowly Changing Dimension (Type 2) table tracking historical and current
    cost prices per product across all stores.
    """
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="cost_prices",
    )
    product_cost_price = models.DecimalField(max_digits=14, decimal_places=2)

    valid_from = models.DateTimeField(db_index=True)
    valid_to = models.DateTimeField(null=True, blank=True, db_index=True)

    is_current = models.BooleanField(default=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_cost_prices",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_cost_prices",
    )
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="closed_cost_prices",
    )

    created_date = models.DateTimeField(auto_now_add=True)
    approved_date = models.DateTimeField(null=True, blank=True)
    closed_date = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-valid_from", "-id"]
        indexes = [
            models.Index(fields=["product", "is_current", "is_active"]),
            models.Index(fields=["product", "valid_from", "valid_to"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["product"],
                condition=Q(is_current=True, is_active=True),
                name="unique_active_current_cost_price_per_product",
            )
        ]

    def clean(self):
        if self.product_cost_price is not None and self.product_cost_price < 0:
            raise ValidationError("Cost price cannot be negative.")
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValidationError("valid_to cannot be before valid_from.")
        if self.closed_date and self.valid_from and self.closed_date < self.valid_from:
            raise ValidationError("closed_date cannot be before valid_from.")
        if self.is_current and not self.is_active:
            raise ValidationError("A current cost price must also be active.")

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if not self.valid_from:
                self.valid_from = timezone.now()

            if not self.approved_date:
                self.approved_date = self.valid_from

            if self.valid_to and not self.closed_date:
                self.closed_date = self.valid_to
            elif self.closed_date and not self.valid_to:
                self.valid_to = self.closed_date

            if self.valid_to or self.closed_date:
                self.is_current = False
                self.is_active = False
            elif self.is_current:
                self.is_active = True

            if self.is_current and self.is_active:
                effective_change_date = self.valid_from
                closer = self.closed_by or self.approved_by or self.created_by
                qs = CostPriceSCD2.objects.select_for_update().filter(
                    product=self.product,
                    is_current=True,
                    is_active=True,
                )
                if self.pk:
                    qs = qs.exclude(pk=self.pk)

                for prev in qs:
                    close_dt = (
                        prev.valid_from
                        if prev.valid_from and prev.valid_from > effective_change_date
                        else effective_change_date
                    )
                    prev.is_current = False
                    prev.is_active = False
                    prev.valid_to = close_dt
                    prev.closed_date = close_dt
                    prev.closed_by = closer
                    prev.save(
                        update_fields=[
                            "is_current",
                            "is_active",
                            "valid_to",
                            "closed_date",
                            "closed_by",
                        ]
                    )

            super().save(*args, **kwargs)

    def __str__(self):
        status = "CURRENT" if (self.is_current and self.is_active) else "CLOSED"
        return (
            f"All Stores | {self.product.product_name} | "
            f"{self.product_cost_price} ({status})"
        )


class SellingPriceSCD2(models.Model):
    """
    Slowly Changing Dimension (Type 2) table tracking historical and current
    selling prices per product across all stores.
    """
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="selling_prices",
    )
    product_selling_price = models.DecimalField(max_digits=14, decimal_places=2)

    valid_from = models.DateTimeField(db_index=True)
    valid_to = models.DateTimeField(null=True, blank=True, db_index=True)

    is_current = models.BooleanField(default=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_selling_prices",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_selling_prices",
    )
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="closed_selling_prices",
    )

    created_date = models.DateTimeField(auto_now_add=True)
    approved_date = models.DateTimeField(null=True, blank=True)
    closed_date = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-valid_from", "-id"]
        indexes = [
            models.Index(fields=["product", "is_current", "is_active"]),
            models.Index(fields=["product", "valid_from", "valid_to"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["product"],
                condition=Q(is_current=True, is_active=True),
                name="unique_active_current_price_per_product",
            )
        ]

    def clean(self):
        if self.product_selling_price is not None and self.product_selling_price < 0:
            raise ValidationError("Selling price cannot be negative.")
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValidationError("valid_to cannot be before valid_from.")
        if self.closed_date and self.valid_from and self.closed_date < self.valid_from:
            raise ValidationError("closed_date cannot be before valid_from.")
        if self.is_current and not self.is_active:
            raise ValidationError("A current selling price must also be active.")

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if not self.valid_from:
                self.valid_from = timezone.now()

            if not self.approved_date:
                self.approved_date = self.valid_from

            if self.valid_to and not self.closed_date:
                self.closed_date = self.valid_to
            elif self.closed_date and not self.valid_to:
                self.valid_to = self.closed_date

            if self.valid_to or self.closed_date:
                self.is_current = False
                self.is_active = False
            elif self.is_current:
                self.is_active = True

            if self.is_current and self.is_active:
                effective_change_date = self.valid_from
                closer = self.closed_by or self.approved_by or self.created_by
                qs = SellingPriceSCD2.objects.select_for_update().filter(
                    product=self.product,
                    is_current=True,
                    is_active=True,
                )
                if self.pk:
                    qs = qs.exclude(pk=self.pk)

                for prev in qs:
                    close_dt = (
                        prev.valid_from
                        if prev.valid_from and prev.valid_from > effective_change_date
                        else effective_change_date
                    )
                    prev.is_current = False
                    prev.is_active = False
                    prev.valid_to = close_dt
                    prev.closed_date = close_dt
                    prev.closed_by = closer
                    prev.save(
                        update_fields=[
                            "is_current",
                            "is_active",
                            "valid_to",
                            "closed_date",
                            "closed_by",
                        ]
                    )

            super().save(*args, **kwargs)

    def __str__(self):
        status = "CURRENT" if (self.is_current and self.is_active) else "CLOSED"
        return (
            f"All Stores | {self.product.product_name} | "
            f"{self.product_selling_price} ({status})"
        )

class InventoryTransaction(models.Model):
    TXN_BBF = "BBF"
    TXN_PURCHASE = "purchase"
    TXN_SALES = "Sales"
    TXN_RETURN = "return"
    TXN_IN_TRANSFER = "in-transfer"
    TXN_OUT_TRANSFER = "out-transfer"

    TRANSACTION_TYPE_CHOICES = [
        (TXN_BBF, "BBF"),
        (TXN_PURCHASE, "purchase"),
        (TXN_SALES, "Sales"),
        (TXN_RETURN, "return"),
        (TXN_IN_TRANSFER, "in-transfer"),
        (TXN_OUT_TRANSFER, "out-transfer"),
    ]

    INFLOW_TYPES = {TXN_BBF, TXN_PURCHASE, TXN_RETURN, TXN_IN_TRANSFER}
    OUTFLOW_TYPES = {TXN_SALES, TXN_OUT_TRANSFER}

    transaction_id = models.CharField(max_length=20, unique=True, blank=True, db_index=True)
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="transactions",
    )
    product_store = models.ForeignKey(
        Store,
        on_delete=models.PROTECT,
        related_name="inventory_transactions",
    )
    transaction_type = models.CharField(max_length=20, choices=TRANSACTION_TYPE_CHOICES, db_index=True)
    quantity = models.IntegerField()
    unit_price = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    reference = models.CharField(max_length=120, blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    transaction_date = models.DateTimeField(default=timezone.now, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inventory_transactions_created",
    )

    class Meta:
        ordering = ["-transaction_date", "-id"]
        indexes = [
            models.Index(fields=["product_store", "product", "transaction_date"]),
        ]

    @property
    def product_name_snapshot(self):
        return self.product.product_name

    @property
    def signed_quantity(self) -> int:
        if self.transaction_type in self.INFLOW_TYPES:
            return abs(self.quantity)
        if self.transaction_type in self.OUTFLOW_TYPES:
            return -abs(self.quantity)
        return self.quantity

    def clean(self):
        if self.quantity is not None and self.quantity <= 0:
            raise ValidationError("Quantity must be greater than zero.")

    def save(self, *args, **kwargs):
        from .service import apply_transaction_to_store_balance, allocate_next_transaction_id
        from .utils import get_active_selling_price

        is_new = self.pk is None
        with transaction.atomic():
            if self.transaction_type == self.TXN_SALES and self.product_id and self.product_store_id:
                scd_price = get_active_selling_price(
                    store=self.product_store,
                    product=self.product,
                    at_time=self.transaction_date,
                )
                if scd_price is not None:
                    self.unit_price = scd_price

            if is_new:
                self.full_clean()
                if not self.transaction_id:
                    self.transaction_id = allocate_next_transaction_id()
                super().save(*args, **kwargs)
                apply_transaction_to_store_balance(self)
            else:
                old = InventoryTransaction.objects.select_for_update().get(pk=self.pk)
                apply_transaction_to_store_balance(old, reverse=True)
                self.full_clean()
                super().save(*args, **kwargs)
                apply_transaction_to_store_balance(self, reverse=False)

    def __str__(self):
        return (
            f"{self.transaction_id} | {self.product_store.store} | "
            f"{self.product.product_id} ({self.product.product_name}) | "
            f"{self.transaction_type}: {self.quantity}"
        )


class InventoryStore(models.Model):
    """
    Current stock balance per Product and Store.
    Formula: balance = (BBF + purchase + return + in-transfer) - (Sales + out-transfer)
    """
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="store_balances",
    )
    product_store = models.ForeignKey(
        Store,
        on_delete=models.PROTECT,
        related_name="product_balances",
    )
    balance = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("product", "product_store")
        ordering = ["product_store__store", "product__product_id"]

    @property
    def product_name(self):
        return self.product.product_name

    def recalculate_from_history(self) -> int:
        txns = InventoryTransaction.objects.filter(
            product=self.product,
            product_store=self.product_store,
        ).only("transaction_type", "quantity")
        total = sum(txn.signed_quantity for txn in txns)
        InventoryStore.objects.filter(pk=self.pk).update(balance=total, updated_at=timezone.now())
        self.balance = total
        return total

    def __str__(self):
        return f"{self.product_store.store} - {self.product.product_id} ({self.product.product_name}): {self.balance}"

class Invoice(models.Model):
    STATUS_DRAFT = "DRAFT"
    STATUS_ISSUED = "ISSUED"
    STATUS_CANCELLED = "CANCELLED"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_ISSUED, "Issued"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    invoice_number = models.CharField(max_length=40, unique=True, db_index=True)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="invoices")
    customer_name = models.CharField(max_length=160)
    customer_phone = models.CharField(max_length=40, blank=True)
    customer_email = models.EmailField(blank=True)
    invoice_date = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ISSUED)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_invoices",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-invoice_date", "-id"]

    def __str__(self):
        return f"{self.invoice_number} — {self.customer_name}"

    @property
    def subtotal(self):
        return sum((line.line_total for line in self.lines.all()), Decimal("0.00"))

    @property
    def total_quantity(self):
        return sum((line.quantity for line in self.lines.all()), Decimal("0.00"))

    @property
    def total_discount(self):
        return sum(
            (Decimal(str(line.discount or Decimal("0.00"))) for line in self.lines.all()),
            Decimal("0.00"),
        )

    @property
    def total_cost(self):
        return sum(
            (line.total_cost for line in self.lines.all()),
            Decimal("0.00"),
        )

    @property
    def total_profit(self):
        return (self.subtotal - self.total_discount) - self.total_cost
    
    @property
    def net_total(self):
        return self.subtotal - self.total_discount


class InvoiceLine(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="invoice_lines")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    unit_price = models.DecimalField(max_digits=14, decimal_places=2)
    cost_price = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    discount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    inventory_transaction = models.OneToOneField(
        InventoryTransaction,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoice_line",
    )

    class Meta:
        ordering = ["id"]

    @property
    def gross_amount(self):
        return (self.quantity or Decimal("0.00")) * (self.unit_price or Decimal("0.00"))

    @property
    def line_total(self):
        return self.gross_amount

    @property
    def net_line_total(self):
        return self.gross_amount - (self.discount or Decimal("0.00"))

    @property
    def total_cost(self):
        return (self.quantity or Decimal("0.00")) * (self.cost_price or Decimal("0.00"))

    @property
    def line_profit(self):
        return self.net_line_total - self.total_cost


class TransferOrder(models.Model):
    STATUS_PENDING = "Pending"
    STATUS_IN_TRANSIT = "In Transit"
    STATUS_PARTIALLY_RECEIVED = "Partially Received"
    STATUS_COMPLETED = "Completed"

    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_IN_TRANSIT, "In Transit"),
        (STATUS_PARTIALLY_RECEIVED, "Partially Received"),
        (STATUS_COMPLETED, "Completed"),
    ]

    transfer_id = models.CharField(max_length=50, unique=True, blank=True, db_index=True)
    pickup_station = models.ForeignKey(
        Store,
        on_delete=models.RESTRICT,
        related_name="transfers_out",
    )
    destination_station = models.ForeignKey(
        Store,
        on_delete=models.RESTRICT,
        related_name="transfers_in",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        db_index=True,
    )

    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    prepared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="prepared_transfers",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_transfers",
    )

    class Meta:
        ordering = ["-created_at", "-id"]

    def clean(self):
        if (
            self.pickup_station_id
            and self.destination_station_id
            and self.pickup_station_id == self.destination_station_id
        ):
            raise ValidationError("Sending store and receiving store must be different.")

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if not self.transfer_id:
                super().save(*args, **kwargs)
                self.transfer_id = f"TFR/{self.pk:08d}"
                super().save(update_fields=["transfer_id"])
            else:
                super().save(*args, **kwargs)

    def __str__(self):
        return self.transfer_id or f"Transfer #{self.pk}"


class TransferLineItem(models.Model):
    STATUS_IN_TRANSIT = "In Transit"
    STATUS_ACCEPTED_FULL = "Completely Accepted"
    STATUS_ACCEPTED_DISCREPANCY = "Partially Accepted"

    ITEM_STATUS = [
        (STATUS_IN_TRANSIT, "In Transit"),
        (STATUS_ACCEPTED_FULL, "Completely Accepted"),
        (STATUS_ACCEPTED_DISCREPANCY, "Partially Accepted"),
    ]

    transfer_order = models.ForeignKey(
        TransferOrder,
        on_delete=models.CASCADE,
        related_name="items",
    )
    item_id = models.CharField(max_length=50, unique=True, blank=True, db_index=True)
    product = models.ForeignKey(
        Product,
        on_delete=models.RESTRICT,
        related_name="transfer_line_items",
    )

    transfer_quantity = models.IntegerField()
    received_quantity = models.IntegerField(default=0)
    variance_quantity = models.IntegerField(default=0)

    outbound_txn_id = models.CharField(max_length=20, blank=True, null=True, db_index=True)
    inbound_txn_id = models.CharField(max_length=20, blank=True, null=True, db_index=True)

    outbound_transaction = models.OneToOneField(
        "InventoryTransaction",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="outbound_transfer_item",
    )
    inbound_transaction = models.OneToOneField(
        "InventoryTransaction",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inbound_transfer_item",
    )

    discrepancy_reason = models.CharField(max_length=255, blank=True, null=True)
    status = models.CharField(
        max_length=30,
        choices=ITEM_STATUS,
        default=STATUS_IN_TRANSIT,
        db_index=True,
    )

    class Meta:
        ordering = ["id"]

    def clean(self):
        if self.transfer_quantity is not None and self.transfer_quantity <= 0:
            raise ValidationError("Transfer quantity must be greater than zero.")
        if self.received_quantity is not None and self.received_quantity < 0:
            raise ValidationError("Received quantity cannot be negative.")

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if not self.item_id:
                super().save(*args, **kwargs)
                self.item_id = f"ITM/{self.pk:08d}"
                super().save(update_fields=["item_id"])
            else:
                super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.transfer_quantity}x {self.product.product_name} on {self.transfer_order.transfer_id}"
    
class ServiceInquiry(models.Model):
    full_name = models.CharField(max_length=150)
    contact = models.CharField(max_length=150)
    service_category = models.CharField(max_length=150)
    details = models.TextField()

    is_action = models.BooleanField(default=False, db_index=True)
    submitted_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-submitted_at"]

    def __str__(self):
        return f"{self.full_name} — {self.service_category} ({self.submitted_at:%Y-%m-%d %H:%M})"


class InquiryRemark(models.Model):
    inquiry = models.ForeignKey(
        ServiceInquiry,
        on_delete=models.CASCADE,
        related_name="remarks",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inquiry_remarks",
    )
    comment = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def save(self, *args, **kwargs):
        with transaction.atomic():
            super().save(*args, **kwargs)
            if not self.inquiry.is_action:
                self.inquiry.is_action = True
                self.inquiry.save(update_fields=["is_action", "updated_at"])

    def __str__(self):
        who = self.author.get_username() if self.author else "Staff"
        return f"Remark by {who} on #{self.inquiry_id} at {self.created_at:%Y-%m-%d %H:%M}"