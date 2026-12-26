from decimal import Decimal, ROUND_HALF_UP
from collections import defaultdict
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, IntegerField, Q, Sum, Value, CharField, Q
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone
from .utils import parse_date_range
from django.core.paginator import Paginator
from io import BytesIO
from .models import *
from access.models import *
from .utils import *

from django.contrib.auth import get_user_model
from django.db.models.functions import Cast


User = get_user_model()

def can_switch_stores(user) -> bool:
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return True
    role = (getattr(user, "role", "") or "").upper()
    return role in {"ADMIN", "MANAGER"}

def paginate_queryset(queryset, page_number, per_page: int = 3):
    paginator = Paginator(queryset, per_page)
    raw_page = "" if page_number is None else str(page_number).strip()
    page_obj = paginator.get_page(raw_page or 1)
    return paginator, page_obj

STORE_BALANCE_COLUMNS = [
    ("Product ID", lambda item: item.product.product_id),
    ("Product Name", lambda item: item.product.product_name),
    ("Category", lambda item: item.product.category.category if item.product.category else ""),
    ("Product Store", lambda item: item.product_store.store if item.product_store else ""),
    ("Balance", lambda item: item.balance),
]

PRODUCT_CATALOG_COLUMNS = [
    ("Product ID", lambda p: p.product_id),
    ("Slug", lambda p: p.slug),
    ("Product Name", lambda p: p.product_name),
    ("Category", lambda p: p.category.category if p.category else ""),
    ("Unit Price", lambda p: p.unit_price),
    ("Published", lambda p: "Yes" if p.is_publish else "No"),
    ("Featured", lambda p: "Yes" if p.is_featured else "No"),
]

SERVICE_INQUIRY_COLUMNS = [
    ("ID", lambda q: q.pk),
    ("Submitted At", lambda q: q.submitted_at.strftime("%Y-%m-%d %H:%M") if q.submitted_at else ""),
    ("Full Name", lambda q: q.full_name),
    ("Contact", lambda q: q.contact),
    ("Category", lambda q: q.service_category),
    ("Actioned", lambda q: "Yes" if q.is_action else "No"),
    ("Remarks Count", lambda q: q.remarks.count()),
    ("Details", lambda q: q.details),
]


def build_store_balances_workbook(balances) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=balances,
        sheet_title="Store Inventory Balances",
        columns=STORE_BALANCE_COLUMNS,
    )


def build_products_workbook(products) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=products,
        sheet_title="Products Catalog",
        columns=PRODUCT_CATALOG_COLUMNS,
    )

def get_filtered_products(*, q: str = "", category_id: str = ""):
    q_clean = (q or "").strip()
    category_clean = (category_id or "").strip()

    qs = (
        Product.objects.select_related("category")
        .prefetch_related("properties", "images")
        .order_by("product_id", "product_name")
    )
    if q_clean:
        qs = qs.filter(Q(product_name__icontains=q_clean) | Q(product_id__icontains=q_clean))
    if category_clean:
        qs = qs.filter(category_id=category_clean)

    return qs

def build_inquiries_workbook(inquiries) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=inquiries,
        sheet_title="Service Inquiries",
        columns=SERVICE_INQUIRY_COLUMNS,
    )

INVENTORY_MOVEMENT_COLUMNS = [
    ("Product Code", lambda r: r.get("product_code", "") if isinstance(r, dict) else getattr(r, "product_code", "")),
    ("Product Category", lambda r: r.get("product_category", "") if isinstance(r, dict) else getattr(r, "product_category", "")),
    ("Product Name", lambda r: r.get("product_name", "") if isinstance(r, dict) else getattr(r, "product_name", "")),
    ("BBF", lambda r: r.get("bbf", 0) if isinstance(r, dict) else getattr(r, "bbf", 0)),
    ("Purchase", lambda r: r.get("purchase", 0) if isinstance(r, dict) else getattr(r, "purchase", 0)),
    ("Sales", lambda r: r.get("sales", 0) if isinstance(r, dict) else getattr(r, "sales", 0)),
    ("In-Transfer", lambda r: r.get("in_transfer", 0) if isinstance(r, dict) else getattr(r, "in_transfer", 0)),
    ("Out-Transfer", lambda r: r.get("out_transfer", 0) if isinstance(r, dict) else getattr(r, "out_transfer", 0)),
    ("Return", lambda r: r.get("return", 0) if isinstance(r, dict) else getattr(r, "return", 0)),
    ("Balance", lambda r: r.get("balance", 0) if isinstance(r, dict) else getattr(r, "balance", 0)),
]


def build_inventory_movement_workbook(rows) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=rows,
        sheet_title="Inventory Movement",
        columns=INVENTORY_MOVEMENT_COLUMNS,
    )

def _val(obj, key, default=""):
    if isinstance(obj, dict):
        val = obj.get(key, default)
        return default if val is None else val
    val = getattr(obj, key, default)
    return default if val is None else val


DAILY_INVENTORY_SUMMARY_COLUMNS = [
    ("Date", lambda r: _val(r, "txn_date").strftime("%Y-%m-%d") if _val(r, "txn_date") else ""),
    ("Product ID", lambda r: _val(r, "product__product_id", "")),
    ("Product Name", lambda r: _val(r, "product__product_name", "")),
    ("Purchase Qty", lambda r: _val(r, "purchase_qty", 0)),
    ("Sales Qty", lambda r: _val(r, "sales_qty", 0)),
    ("In-Transfer Qty", lambda r: _val(r, "in_transfer_qty", 0)),
    ("Out-Transfer Qty", lambda r: _val(r, "out_transfer_qty", 0)),
    ("Return Qty", lambda r: _val(r, "return_qty", 0)),
]

DAILY_SALES_SUMMARY_COLUMNS = [
    ("Date", lambda r: _val(r, "txn_date").strftime("%Y-%m-%d") if _val(r, "txn_date") else ""),
    ("Product ID", lambda r: _val(r, "product__product_id", "")),
    ("Product Name", lambda r: _val(r, "product__product_name", "")),
    ("Sales Qty", lambda r: _val(r, "sales_qty", 0)),
    ("Sales Amount", lambda r: _val(r, "sales_amount", 0)),
]


def build_daily_inventory_summary_workbook(rows) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=rows,
        sheet_title="Daily Inventory Summary",
        columns=DAILY_INVENTORY_SUMMARY_COLUMNS,
    )


def build_daily_sales_summary_workbook(rows) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=rows,
        sheet_title="Daily Sales Summary",
        columns=DAILY_SALES_SUMMARY_COLUMNS,
    )

INVOICE_LIST_COLUMNS = [
    ("Invoice #", lambda inv: inv.invoice_number),
    ("Customer Name", lambda inv: inv.customer_name),
    ("Customer Phone", lambda inv: inv.customer_phone or ""),
    ("Store", lambda inv: str(inv.store) if inv.store else ""),
    ("Date", lambda inv: inv.invoice_date.strftime("%d/%m/%Y %H:%M") if inv.invoice_date else ""),
    ("Items", lambda inv: inv.lines.count()),
    ("Cost Price", lambda inv: inv.total_cost),
    ("Actual Selling Price", lambda inv: inv.subtotal),
    ("Net Pay", lambda inv: inv.net_total),
    ("Profit", lambda inv: inv.total_profit),
]


def build_invoices_workbook(invoices) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=invoices,
        sheet_title="Customer Invoices",
        columns=INVOICE_LIST_COLUMNS,
    )
    
INVOICE_PRODUCT_PROFIT_COLUMNS = [
    ("Product ID", lambda r: r.get("product_id_display", "")),
    ("Product Category", lambda r: r.get("product_category", "")),
    ("Product Name", lambda r: r.get("product_name", "")),
    ("Qty Sold", lambda r: r.get("quantity_sold", Decimal("0.000"))),
    ("Cost Price", lambda r: r.get("cost_price", Decimal("0.00"))),
    ("Actual Selling Price", lambda r: r.get("selling_price", Decimal("0.00"))),
    ("Discount", lambda r: r.get("discount", Decimal("0.00"))),
    ("Net Pay", lambda r: r.get("net_pay", Decimal("0.00"))),
    ("Profit", lambda r: r.get("profit", Decimal("0.00"))),
]


def get_invoice_product_profit_rows(
    *,
    store_id: str = "",
    search_query: str = "",
    start_dt=None,
    end_dt=None,
):
    lines = (
        InvoiceLine.objects.select_related(
            "product",
            "product__category",
            "invoice",
            "invoice__store",
        )
        .filter(invoice__status=Invoice.STATUS_ISSUED)
    )

    if store_id:
        lines = lines.filter(invoice__store_id=store_id)
    if start_dt:
        lines = lines.filter(invoice__invoice_date__gte=start_dt)
    if end_dt:
        lines = lines.filter(invoice__invoice_date__lte=end_dt)
    if start_dt and end_dt and start_dt > end_dt:
        lines = lines.none()

    if search_query:
        lines = lines.filter(
            Q(product__product_name__icontains=search_query)
            | Q(product__product_code__icontains=search_query)
            | Q(product__category__category_name__icontains=search_query)
        )

    grouped = defaultdict(
        lambda: {
            "product_id_display": "—",
            "product_category": "—",
            "product_name": "",
            "quantity_sold": Decimal("0.000"),
            "cost_price": Decimal("0.00"),
            "selling_price": Decimal("0.00"),
            "discount": Decimal("0.00"),
            "net_pay": Decimal("0.00"),
            "profit": Decimal("0.00"),
        }
    )

    for line in lines:
        product = line.product
        qty = Decimal(str(line.quantity or Decimal("0.000")))
        line_cost = Decimal(str(line.total_cost or Decimal("0.00")))
        line_gross = Decimal(str(line.gross_amount or Decimal("0.00")))
        line_discount = Decimal(str(line.discount or Decimal("0.00")))
        line_net = Decimal(str(line.net_line_total or Decimal("0.00")))
        line_profit = Decimal(str(line.line_profit or Decimal("0.00")))

        bucket = grouped[line.product_id]
        bucket["product_id_display"] = getattr(product, "product_code", None) or str(product.pk)
        bucket["product_category"] = (
            getattr(getattr(product, "category", None), "category_name", None)
            or str(getattr(product, "category", None) or "—")
        )
        bucket["product_name"] = getattr(product, "product_name", None) or str(product)
        bucket["quantity_sold"] += qty
        bucket["cost_price"] += line_cost
        bucket["selling_price"] += line_gross
        bucket["discount"] += line_discount
        bucket["net_pay"] += line_net
        bucket["profit"] += line_profit

    product_rows = sorted(
        grouped.values(),
        key=lambda r: r["profit"],
        reverse=True,
    )

    totals = {
        "quantity_sold": sum((r["quantity_sold"] for r in product_rows), Decimal("0.000")),
        "cost_price": sum((r["cost_price"] for r in product_rows), Decimal("0.00")),
        "selling_price": sum((r["selling_price"] for r in product_rows), Decimal("0.00")),
        "discount": sum((r["discount"] for r in product_rows), Decimal("0.00")),
        "net_pay": sum((r["net_pay"] for r in product_rows), Decimal("0.00")),
        "profit": sum((r["profit"] for r in product_rows), Decimal("0.00")),
    }
    return product_rows, totals


def build_invoice_product_profit_workbook(product_rows) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=product_rows,
        sheet_title="Profit by Product",
        columns=INVOICE_PRODUCT_PROFIT_COLUMNS,
    )

INVENTORY_TRANSACTION_COLUMNS = [
    ("Txn ID", lambda t: t.transaction_id),
    ("Store", lambda t: t.product_store.store if t.product_store else ""),
    ("Product ID", lambda t: t.product.product_id if t.product else ""),
    ("Product Name", lambda t: t.product.product_name if t.product else ""),
    ("Type", lambda t: t.transaction_type),
    ("Qty", lambda t: t.quantity),
    ("Unit Price", lambda t: t.unit_price),
    ("Reference", lambda t: t.reference or ""),
    ("Date", lambda t: t.transaction_date.strftime("%Y-%m-%d %H:%M") if t.transaction_date else ""),
    ("Created By", lambda t: t.created_by.get_username() if t.created_by else ""),
]


def build_transactions_workbook(queryset) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=queryset,
        sheet_title="Inventory Transactions",
        columns=INVENTORY_TRANSACTION_COLUMNS,
    )

def get_filtered_store_balances(
    *,
    user,
    can_switch: bool,
    store_id: str = "",
    q: str = "",
):
    store_id = (store_id or "").strip()
    q = (q or "").strip()

    balances = (
        InventoryStore.objects.select_related("product", "product__category", "product_store")
        .order_by("product__product_id", "product_store__store")
    )

    if not can_switch:
        if getattr(user, "store_id", None):
            balances = balances.filter(product_store_id=user.store_id)
        store_id = str(getattr(user, "store_id", None) or "")
    elif store_id:
        balances = balances.filter(product_store_id=store_id)

    if q:
        balances = balances.filter(
            Q(product__product_id__icontains=q) | Q(product__product_name__icontains=q)
        )

    return balances, store_id, q

def allocate_next_product_id(category: ProductCategory) -> str:
    """
    Atomically increments `ProductSequence` for `category`'s 3-letter prefix
    and returns `<PREFIX>-<3_DIGIT_SEQ>` (e.g., `ELE-001`).
    """
    prefix = category_prefix(category.category)
    with transaction.atomic():
        seq_row, _ = ProductSequence.objects.select_for_update().get_or_create(
            prefix=prefix,
            defaults={"last_number": 0},
        )
        ProductSequence.objects.filter(pk=seq_row.pk).update(last_number=F("last_number") + 1)
        seq_row.refresh_from_db(fields=["last_number"])
        return f"{prefix}-{seq_row.last_number:03d}"


def allocate_next_transaction_id() -> str:
    """
    Atomically increments `TransactionSequence` and returns `Txn<7_DIGIT_SEQ>`
    (e.g., `Txn0000001`).
    """
    with transaction.atomic():
        seq_row, _ = TransactionSequence.objects.select_for_update().get_or_create(
            key="INVENTORY_TXN",
            defaults={"last_number": 0},
        )
        TransactionSequence.objects.filter(pk=seq_row.pk).update(last_number=F("last_number") + 1)
        seq_row.refresh_from_db(fields=["last_number"])
        return f"Txn{seq_row.last_number:07d}"


def apply_transaction_to_store_balance(txn: InventoryTransaction, reverse: bool = False) -> InventoryStore:
    """
    Atomically updates `InventoryStore.balance` for `(txn.product, txn.product_store)`.
    Prevents negative stock on outflows (`Sales`, `out-transfer`).
    """
    delta = compute_signed_delta(txn.transaction_type, txn.quantity, reverse=reverse)

    with transaction.atomic():
        stock_row, _ = InventoryStore.objects.select_for_update().get_or_create(
            product=txn.product,
            product_store=txn.product_store,
            defaults={"balance": 0},
        )
        new_balance = stock_row.balance + delta
        if new_balance < 0 and delta < 0:
            raise ValidationError(
                f"Insufficient stock at {txn.product_store.store} for {txn.product.product_name} "
                f"(available: {stock_row.balance}, requested outflow: {abs(delta)})."
            )

        InventoryStore.objects.filter(pk=stock_row.pk).update(
            balance=F("balance") + delta,
            updated_at=timezone.now(),
        )
        stock_row.refresh_from_db(fields=["balance", "updated_at"])
        return stock_row


def save_product_with_details(
    *,
    category: ProductCategory,
    product_name: str,
    product_description: str | None = None,
    unit_price: Decimal = Decimal("0.00"),
    user=None,
    product: Product | None = None,
    properties: list[tuple[str, str]] | None = None,
    image_files: list | None = None,
) -> Product:
    """
    Creates or updates a `Product`, bulk-saves `ProductProperty` rows, and attaches
    up to `MAX_IMAGES_PER_PRODUCT` `ProductImage` rows in a single atomic transaction.
    """
    is_edit = product is not None
    image_files = list(image_files or [])
    properties = list(properties or [])

    existing_images = product.images.count() if is_edit else 0
    if existing_images + len(image_files) > ProductImage.MAX_IMAGES_PER_PRODUCT:
        raise ValidationError(
            f"Maximum of {ProductImage.MAX_IMAGES_PER_PRODUCT} images allowed per product."
        )

    with transaction.atomic():
        if not is_edit:
            product = Product(
                category=category,
                product_name=product_name,
                product_description=product_description,
                unit_price=unit_price,
                created_by=user,
            )
        else:
            product.category = category
            product.product_name = product_name
            product.product_description = product_description
            product.unit_price = unit_price

        product.save()

        if is_edit:
            product.properties.all().delete()

        prop_objs = [
            ProductProperty(
                product=product,
                property_name=name.strip(),
                property_value=val.strip(),
                order=idx,
            )
            for idx, (name, val) in enumerate(properties)
            if name and name.strip() and val and val.strip()
        ]
        if prop_objs:
            ProductProperty.objects.bulk_create(prop_objs)

        for img_file in image_files[: ProductImage.MAX_IMAGES_PER_PRODUCT]:
            ProductImage.objects.create(product=product, image=img_file)

    return product


def record_inventory_transaction(
    *,
    product: Product,
    transaction_type: str,
    quantity: int,
    user=None,
    requested_store: Store | None = None,
    unit_price: Decimal | None = None,
    reference: str | None = None,
    notes: str | None = None,
    transaction_date=None,
) -> InventoryTransaction:
    """
    Resolves the target store from `user` (unless authorized to switch),
    auto-fills `SellingPriceSCD2` unit price across all stores for `Sales`,
    generates `Txn0000001`, and atomically updates `InventoryStore`.
    """
    target_store = resolve_user_store(user, requested_store)
    txn_dt = transaction_date or timezone.now()

    if transaction_type == InventoryTransaction.TXN_SALES:
        final_price = get_active_selling_price(
            product=product,
            store=target_store,
            at_time=txn_dt,
            current_only=txn_dt is None,
        )
    else:
        final_price = unit_price if unit_price is not None else product.unit_price

    with transaction.atomic():
        txn = InventoryTransaction(
            product=product,
            product_store=target_store,
            transaction_type=transaction_type,
            quantity=quantity,
            unit_price=final_price,
            reference=reference,
            notes=notes,
            transaction_date=txn_dt,
            created_by=user,
        )
        txn.save()
        return txn

SELLING_PRICE_COLUMNS = [
    ("Product ID", lambda r: r.product.product_id if r.product else ""),
    ("Product Name", lambda r: r.product.product_name if r.product else ""),
    ("Selling Price", lambda r: r.product_selling_price),
    ("Valid From", lambda r: r.valid_from.strftime("%Y-%m-%d %H:%M") if r.valid_from else ""),
    ("Valid To", lambda r: r.valid_to.strftime("%Y-%m-%d %H:%M") if r.valid_to else ""),
    ("Status", lambda r: "CURRENT" if (r.is_current and r.is_active) else "CLOSED"),
    ("Created By", lambda r: r.created_by.get_username() if r.created_by else ""),
    ("Closed By", lambda r: r.closed_by.get_username() if r.closed_by else ""),
]


def get_filtered_selling_prices(*, q: str = "", status: str = ""):
    qs = SellingPriceSCD2.objects.select_related(
        "product", "created_by", "closed_by"
    ).order_by("-valid_from", "-id")

    q_clean = (q or "").strip()
    status_clean = (status or "").strip().lower()

    if q_clean:
        qs = qs.filter(
            Q(product__product_id__icontains=q_clean)
            | Q(product__product_name__icontains=q_clean)
        )

    if status_clean == "current":
        qs = qs.filter(is_current=True, is_active=True)
    elif status_clean == "closed":
        qs = qs.filter(Q(is_current=False) | Q(is_active=False))

    return qs


def build_selling_prices_workbook(queryset) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=queryset,
        sheet_title="Selling Prices SCD2",
        columns=SELLING_PRICE_COLUMNS,
    )

def set_selling_price_scd2(
    *,
    product: Product,
    product_selling_price: Decimal,
    user=None,
    requested_store: Store | None = None,
    valid_from=None,
) -> SellingPriceSCD2:
    effective_from = valid_from or timezone.now()

    with transaction.atomic():
        record = SellingPriceSCD2(
            product=product,
            product_selling_price=product_selling_price,
            valid_from=effective_from,
            is_current=True,
            is_active=True,
            created_by=user,
            approved_by=user,
            approved_date=effective_from,
        )
        record.clean()
        record.save()
        return record

COST_PRICE_COLUMNS = [
    ("Product ID", lambda r: r.product.product_id if r.product else ""),
    ("Product Name", lambda r: r.product.product_name if r.product else ""),
    ("Cost Price", lambda r: r.product_cost_price),
    ("Valid From", lambda r: r.valid_from.strftime("%Y-%m-%d %H:%M") if r.valid_from else ""),
    ("Valid To", lambda r: r.valid_to.strftime("%Y-%m-%d %H:%M") if r.valid_to else ""),
    ("Status", lambda r: "CURRENT" if (r.is_current and r.is_active) else "CLOSED"),
    ("Created By", lambda r: r.created_by.get_username() if r.created_by else ""),
    ("Closed By", lambda r: r.closed_by.get_username() if r.closed_by else ""),
]


def get_filtered_cost_prices(*, q: str = "", status: str = ""):
    qs = CostPriceSCD2.objects.select_related(
        "product", "created_by", "closed_by"
    ).order_by("-valid_from", "-id")

    q_clean = (q or "").strip()
    status_clean = (status or "").strip().lower()

    if q_clean:
        qs = qs.filter(
            Q(product__product_id__icontains=q_clean)
            | Q(product__product_name__icontains=q_clean)
        )

    if status_clean == "current":
        qs = qs.filter(is_current=True, is_active=True)
    elif status_clean == "closed":
        qs = qs.filter(Q(is_current=False) | Q(is_active=False))

    return qs


def build_cost_prices_workbook(queryset) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=queryset,
        sheet_title="Cost Prices SCD2",
        columns=COST_PRICE_COLUMNS,
    )

def set_cost_price_scd2(
    *,
    product: Product,
    product_cost_price: Decimal,
    user=None,
    requested_store: Store | None = None,
    valid_from=None,
) -> CostPriceSCD2:
    effective_from = valid_from or timezone.now()

    with transaction.atomic():
        record = CostPriceSCD2(
            product=product,
            product_cost_price=product_cost_price,
            valid_from=effective_from,
            is_current=True,
            is_active=True,
            created_by=user,
            approved_by=user,
            approved_date=effective_from,
        )
        record.clean()
        record.save()
        return record


def _to_txn_qty(quantity: Decimal) -> int:
    q = Decimal(str(quantity))
    if q <= 0:
        raise ValidationError("Quantity must be greater than zero.")
    return int(q.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


@transaction.atomic
def create_customer_invoice(
    *,
    store: Store,
    customer_name: str,
    lines_data: list[dict],
    user=None,
    customer_phone: str = "",
    customer_email: str = "",
    invoice_date=None,
    notes: str = "",
) -> Invoice:
    """
    Validates store stock balance (> 0 and sufficient for requested quantity),
    creates an Invoice and its InvoiceLines, resolves each line's unit_price
    from SellingPriceSCD2 and cost_price from CostPriceSCD2, applies line
    discount, and records a 'Sales' InventoryTransaction for `(product, store)`.
    """
    if not store:
        raise ValidationError("Fulfilling store is required.")
    if not lines_data:
        raise ValidationError("At least one invoice line item is required.")

    requested_by_product = defaultdict(Decimal)
    for item in lines_data:
        product = item["product"]
        raw_qty = Decimal(str(item["quantity"]))
        discount = Decimal(str(item.get("discount") or Decimal("0.00")))
        if raw_qty <= 0:
            raise ValidationError(f"Quantity for {product} must be greater than zero.")
        if discount < 0:
            raise ValidationError(f"Discount for {product} cannot be negative.")
        requested_by_product[product.pk] += raw_qty

    for item in lines_data:
        product = item["product"]
        available_qty = get_store_product_balance(store, product)
        total_req_qty = requested_by_product[product.pk]
        if available_qty <= 0:
            raise ValidationError(
                f"{product.product_name} has no available balance in {store.store}."
            )
        if total_req_qty > available_qty:
            raise ValidationError(
                f"Insufficient stock for {product.product_name} in {store.store}: "
                f"requested {total_req_qty}, available {available_qty}."
            )

    effective_date = invoice_date or timezone.now()
    creator = user if getattr(user, "is_authenticated", False) else None

    invoice = Invoice.objects.create(
        invoice_number=generate_invoice_number(),
        store=store,
        customer_name=(customer_name or "").strip(),
        customer_phone=(customer_phone or "").strip(),
        customer_email=(customer_email or "").strip(),
        invoice_date=effective_date,
        status=Invoice.STATUS_ISSUED,
        notes=(notes or "").strip(),
        created_by=creator,
    )

    for item in lines_data:
        product = item["product"]
        raw_qty = Decimal(str(item["quantity"]))
        discount = Decimal(str(item.get("discount") or Decimal("0.00")))
        txn_qty = _to_txn_qty(raw_qty)

        unit_price = get_active_selling_price(
            product=product,
            store=store,
            at_time=effective_date,
            current_only=invoice_date is None,
        )
        cost_price = get_active_cost_price(
            product=product,
            store=store,
            at_time=effective_date,
            current_only=invoice_date is None,
        )

        gross_amount = raw_qty * unit_price
        if discount > gross_amount:
            raise ValidationError(
                f"Discount ({discount}) for {product.product_name} cannot exceed line total ({gross_amount})."
            )

        inv_txn = InventoryTransaction(
            product=product,
            product_store=store,
            transaction_type=InventoryTransaction.TXN_SALES,
            quantity=txn_qty,
            unit_price=unit_price,
            reference=invoice.invoice_number,
            notes=f"Customer Invoice {invoice.invoice_number} — {invoice.customer_name}",
            transaction_date=effective_date,
            created_by=creator,
        )
        inv_txn.save()

        InvoiceLine.objects.create(
            invoice=invoice,
            product=product,
            quantity=raw_qty,
            unit_price=unit_price,
            cost_price=cost_price,
            discount=discount,
            inventory_transaction=inv_txn,
        )

    return invoice


@transaction.atomic
def delete_customer_invoice(invoice: Invoice) -> None:
    """
    Deletes an Invoice, removes its linked InventoryTransaction records, and
    recalculates affected InventoryStore balances for `(product, store)`.
    """
    affected_pairs = set()

    for line in invoice.lines.select_related("product", "inventory_transaction").all():
        affected_pairs.add((line.product_id, invoice.store_id))
        if line.inventory_transaction_id:
            line.inventory_transaction.delete()

    invoice.delete()

    for product_id, store_id in affected_pairs:
        inv_store = InventoryStore.objects.filter(
            product_id=product_id,
            product_store_id=store_id,
        ).first()
        if inv_store:
            inv_store.recalculate_from_history()

def _base_filtered_transactions(
    *,
    store_id: str = "",
    product_query: str = "",
    start_date: str = "",
    end_date: str = "",
):
    start_dt, end_dt, clean_start, clean_end = parse_date_range(start_date, end_date)

    qs = InventoryTransaction.objects.select_related(
        "product",
        "product__category",
        "product_store",
    ).annotate(
        txn_date=TruncDate("transaction_date"),
    )

    if store_id:
        qs = qs.filter(product_store_id=store_id)

    if product_query:
        q_clean = product_query.strip()
        qs = qs.filter(
            Q(product__product_name__icontains=q_clean)
            | Q(product__product_id__icontains=q_clean)
        )

    if start_dt:
        qs = qs.filter(transaction_date__gte=start_dt)
    if end_dt:
        qs = qs.filter(transaction_date__lte=end_dt)

    return qs, clean_start, clean_end


def get_daily_inventory_summary(
    *,
    store_id: str = "",
    product_query: str = "",
    start_date: str = "",
    end_date: str = "",
):
    """
    Returns rows grouped by Date (primary) then Product (secondary) across
    all matching stores:
      date, product_id, product_code, product_name, category_name,
      purchase_qty, sales_qty, in_transfer_qty, out_transfer_qty, return_qty
    """
    qs, clean_start, clean_end = _base_filtered_transactions(
        store_id=store_id,
        product_query=product_query,
        start_date=start_date,
        end_date=end_date,
    )

    zero_int = Value(0, output_field=IntegerField())

    rows = list(
        qs.values(
            "txn_date",
            "product_id",
            "product__product_id",
            "product__product_name",
            "product__category__category",
        )
        .annotate(
            purchase_qty=Coalesce(
                Sum("quantity", filter=Q(transaction_type__iexact="purchase")),
                zero_int,
            ),
            sales_qty=Coalesce(
                Sum("quantity", filter=Q(transaction_type__iexact="sales")),
                zero_int,
            ),
            in_transfer_qty=Coalesce(
                Sum(
                    "quantity",
                    filter=Q(transaction_type__iexact="in_transfer")
                    | Q(transaction_type__iexact="in-transfer")
                    | Q(transaction_type__iexact="in transfer"),
                ),
                zero_int,
            ),
            out_transfer_qty=Coalesce(
                Sum(
                    "quantity",
                    filter=Q(transaction_type__iexact="out_transfer")
                    | Q(transaction_type__iexact="out-transfer")
                    | Q(transaction_type__iexact="out transfer"),
                ),
                zero_int,
            ),
            return_qty=Coalesce(
                Sum("quantity", filter=Q(transaction_type__iexact="return")),
                zero_int,
            ),
        )
        .order_by("-txn_date", "product__product_name", "product__product_id")
    )

    totals = {
        "purchase_qty": sum(r["purchase_qty"] or 0 for r in rows),
        "sales_qty": sum(r["sales_qty"] or 0 for r in rows),
        "in_transfer_qty": sum(r["in_transfer_qty"] or 0 for r in rows),
        "out_transfer_qty": sum(r["out_transfer_qty"] or 0 for r in rows),
        "return_qty": sum(r["return_qty"] or 0 for r in rows),
    }

    return {
        "rows": rows,
        "totals": totals,
        "clean_start": clean_start,
        "clean_end": clean_end,
    }


def get_daily_sales_summary(
    *,
    store_id: str = "",
    product_query: str = "",
    start_date: str = "",
    end_date: str = "",
):
    """
    Returns daily sales rows grouped by Date (primary) then Product (secondary)
    across all matching stores:
      txn_date, product_id, product_code, product_name, category_name,
      sales_qty, sales_amount
    """
    qs, clean_start, clean_end = _base_filtered_transactions(
        store_id=store_id,
        product_query=product_query,
        start_date=start_date,
        end_date=end_date,
    )

    sales_qs = qs.filter(transaction_type__iexact="sales").annotate(
        line_amount=F("quantity") * F("unit_price"),
    )

    rows = list(
        sales_qs.values(
            "txn_date",
            "product_id",
            "product__product_id",
            "product__product_name",
            "product__category__category",
        )
        .annotate(
            sales_qty=Coalesce(Sum("quantity"), Value(0, output_field=IntegerField())),
            sales_amount=Coalesce(Sum("line_amount"), Decimal("0.00")),
        )
        .order_by("-txn_date", "product__product_name", "product__product_id")
    )

    totals = {
        "sales_qty": sum(r["sales_qty"] or 0 for r in rows),
        "sales_amount": sum((r["sales_amount"] or Decimal("0.00")) for r in rows),
    }

    return {
        "rows": rows,
        "totals": totals,
        "clean_start": clean_start,
        "clean_end": clean_end,
    }

def _classify_txn_bucket(txn_type: str) -> str | None:
    normalized = (txn_type or "").strip().lower().replace("-", "_").replace(" ", "_")
    if normalized in {"bbf", "balance_brought_forward", "opening_balance", "opening_stock"}:
        return "bbf"
    if normalized in {"purchase", "purchases", "stock_in", "restock"}:
        return "purchase"
    if normalized in {"sales", "sale"}:
        return "sales"
    if normalized in {"in_transfer", "transfer_in", "inbound_transfer"}:
        return "in_transfer"
    if normalized in {"out_transfer", "transfer_out", "outbound_transfer"}:
        return "out_transfer"
    if normalized in {"return", "returns", "sales_return", "customer_return"}:
        return "return"
    return None


def _format_qty(val: Decimal):
    if val == val.to_integral_value():
        return int(val)
    return format(val.normalize(), "f")


def _to_aware_day_bounds(d):
    if not d:
        return None, None
    tz = timezone.get_current_timezone()
    start_dt = timezone.make_aware(datetime.combine(d, time.min), tz)
    end_dt = timezone.make_aware(datetime.combine(d, time.max), tz)
    return start_dt, end_dt


def get_fixed_business_start_date(store_id: str = "", product_query: str = ""):
    qs = InventoryTransaction.objects.all()
    if store_id:
        qs = qs.filter(product_store_id=store_id)
    if product_query:
        q_clean = product_query.strip()
        qs = qs.filter(
            Q(product__product_name__icontains=q_clean)
            | Q(product__product_id__icontains=q_clean)
        )

    earliest_bbf_txn = (
        qs.filter(transaction_type__iexact="bbf")
        .order_by("transaction_date", "id")
        .first()
    )
    fallback_date = (
        timezone.localtime(earliest_bbf_txn.transaction_date).date()
        if earliest_bbf_txn and earliest_bbf_txn.transaction_date
        else timezone.localdate()
    )
    return BusinessSetting.get_effective_start_date(fallback_date=fallback_date)


def get_inventory_movement_summary(
    *,
    store_id: str = "",
    product_query: str = "",
    start_date: str = "",
    end_date: str = "",
):
    today = timezone.localdate()
    fixed_start_date = get_fixed_business_start_date(
        store_id=store_id,
        product_query=product_query,
    )

    # Start date is always fixed to the automated business starting date
    effective_start_str = fixed_start_date.strftime("%Y-%m-%d")

    # End date defaults to current date when not provided
    requested_end_str = (end_date or "").strip() or today.strftime("%Y-%m-%d")

    _, parsed_end_dt, _, clean_end = parse_date_range(effective_start_str, requested_end_str)
    effective_end_date = (
        timezone.localtime(parsed_end_dt).date() if parsed_end_dt else today
    )

    # Ensure end date is not earlier than the fixed start date
    if effective_end_date < fixed_start_date:
        effective_end_date = fixed_start_date
    clean_end = effective_end_date.strftime("%Y-%m-%d")

    start_dt, _ = _to_aware_day_bounds(fixed_start_date)
    _, end_dt = _to_aware_day_bounds(effective_end_date)

    base_qs = InventoryTransaction.objects.select_related(
        "product",
        "product__category",
        "product_store",
    )

    if store_id:
        base_qs = base_qs.filter(product_store_id=store_id)

    if product_query:
        q_clean = product_query.strip()
        base_qs = base_qs.filter(
            Q(product__product_name__icontains=q_clean)
            | Q(product__product_id__icontains=q_clean)
        )

    bbf_by_product = defaultdict(Decimal)

    # 1. Prior-period net stock strictly before fixed_start_date
    if start_dt:
        prior_qs = base_qs.filter(transaction_date__lt=start_dt)
        for txn in prior_qs:
            prod = txn.product
            if not prod:
                continue
            qty = Decimal(str(txn.quantity or 0))
            bucket = _classify_txn_bucket(txn.transaction_type)
            if bucket in {"bbf", "purchase", "return", "in_transfer"}:
                bbf_by_product[prod.pk] += qty
            elif bucket in {"sales", "out_transfer"}:
                bbf_by_product[prod.pk] -= qty

    # 2. Period movements within [start_dt, end_dt]
    period_qs = base_qs.filter(transaction_date__gte=start_dt, transaction_date__lte=end_dt)

    product_meta = {}
    movements = defaultdict(
        lambda: {
            "bbf": Decimal("0"),
            "purchase": Decimal("0"),
            "sales": Decimal("0"),
            "in_transfer": Decimal("0"),
            "out_transfer": Decimal("0"),
            "return": Decimal("0"),
        }
    )

    for txn in period_qs:
        prod = txn.product
        if not prod:
            continue
        product_meta[prod.pk] = prod
        qty = Decimal(str(txn.quantity or 0))
        bucket = _classify_txn_bucket(txn.transaction_type)
        if bucket == "bbf":
            bbf_by_product[prod.pk] += qty
            movements[prod.pk]["bbf"] += qty
        elif bucket in movements[prod.pk]:
            movements[prod.pk][bucket] += qty

    for prod_id, bbf_val in bbf_by_product.items():
        if bbf_val != 0 and prod_id not in product_meta:
            txn_ref = (
                base_qs.filter(product_id=prod_id)
                .select_related("product", "product__category")
                .first()
            )
            if txn_ref and txn_ref.product:
                product_meta[prod_id] = txn_ref.product

    sorted_products = sorted(
        product_meta.values(),
        key=lambda p: ((p.product_id or "").lower(), (p.product_name or "").lower()),
    )

    rows = []
    tot_bbf = Decimal("0")
    tot_purchase = Decimal("0")
    tot_sales = Decimal("0")
    tot_in_transfer = Decimal("0")
    tot_out_transfer = Decimal("0")
    tot_return = Decimal("0")
    tot_balance = Decimal("0")

    for prod in sorted_products:
        bbf = bbf_by_product[prod.pk]
        m = movements[prod.pk]
        purchase = m["purchase"]
        sales = m["sales"]
        in_transfer = m["in_transfer"]
        out_transfer = m["out_transfer"]
        ret = m["return"]

        balance = (bbf + purchase + ret + in_transfer) - (sales + out_transfer)

        tot_bbf += bbf
        tot_purchase += purchase
        tot_sales += sales
        tot_in_transfer += in_transfer
        tot_out_transfer += out_transfer
        tot_return += ret
        tot_balance += balance

        rows.append({
            "product_code": prod.product_id,
            "product_category": prod.category.category if prod.category else "—",
            "product_name": prod.product_name,
            "bbf": _format_qty(bbf),
            "purchase": _format_qty(purchase),
            "sales": _format_qty(sales),
            "in_transfer": _format_qty(in_transfer),
            "out_transfer": _format_qty(out_transfer),
            "return": _format_qty(ret),
            "balance": _format_qty(balance),
            "balance_raw": balance,
        })

    totals = {
        "bbf": _format_qty(tot_bbf),
        "purchase": _format_qty(tot_purchase),
        "sales": _format_qty(tot_sales),
        "in_transfer": _format_qty(tot_in_transfer),
        "out_transfer": _format_qty(tot_out_transfer),
        "return": _format_qty(tot_return),
        "balance": _format_qty(tot_balance),
    }

    return {
        "rows": rows,
        "totals": totals,
        "clean_start": effective_start_str,
        "clean_end": clean_end,
        "start_date_display": fixed_start_date.strftime("%d/%m/%y"),
        "today_date": today.strftime("%d/%m/%y"),
    }

def get_filtered_invoices(
    store_id: str = "",
    customer_query: str = "",
    start_dt=None,
    end_dt=None,
):
    qs = (
        Invoice.objects.select_related("store")
        .prefetch_related("lines__product")
        .order_by("-invoice_date", "-pk")
    )

    clean_store_id = (store_id or "").strip()
    clean_customer = (customer_query or "").strip()

    if clean_store_id:
        qs = qs.filter(store_id=clean_store_id)

    if clean_customer:
        qs = qs.filter(
            Q(customer_name__icontains=clean_customer)
            | Q(customer_phone__icontains=clean_customer)
            | Q(invoice_number__icontains=clean_customer)
        )

    if start_dt:
        qs = qs.filter(invoice_date__gte=start_dt)

    if end_dt:
        qs = qs.filter(invoice_date__lte=end_dt)

    if start_dt and end_dt and start_dt > end_dt:
        return qs.none()

    return qs


def summarize_invoices(invoices):
    totals = {
        "items": 0,
        "cost_price": Decimal("0.00"),
        "selling_price": Decimal("0.00"),
        "net_pay": Decimal("0.00"),
        "profit": Decimal("0.00"),
    }

    for inv in invoices:
        totals["items"] += inv.lines.count()
        totals["cost_price"] += Decimal(str(inv.total_cost or Decimal("0.00")))
        totals["selling_price"] += Decimal(str(inv.subtotal or Decimal("0.00")))
        totals["net_pay"] += Decimal(str(inv.net_total or Decimal("0.00")))
        totals["profit"] += Decimal(str(inv.total_profit or Decimal("0.00")))

    return totals

@transaction.atomic
def create_out_transfer(
    *,
    pickup_station: Store,
    destination_station: Store,
    items_data: list[dict],
    user=None,
    transfer_date=None,
) -> TransferOrder:
    """
    Creates a TransferOrder and TransferLineItems, validates sending store stock,
    creates an 'out-transfer' InventoryTransaction per item (which allocates
    `Txn...` and deducts sending store `InventoryStore.balance`), and records
    `outbound_txn_id` on each line item.
    """
    if not pickup_station or not destination_station:
        raise ValidationError("Both sending store and receiving store are required.")
    if pickup_station.pk == destination_station.pk:
        raise ValidationError("Sending store and destination store must be different.")

    cleaned_items = [
        row
        for row in items_data
        if row.get("product") is not None and row.get("transfer_quantity") is not None
    ]
    if not cleaned_items:
        raise ValidationError("Add at least one product and quantity to transfer.")

    requested_by_product = defaultdict(int)
    normalized_rows = []
    for row in cleaned_items:
        product = row["product"]
        qty = _to_txn_qty(Decimal(str(row["transfer_quantity"])))
        requested_by_product[product.pk] += qty
        normalized_rows.append((product, qty))

    for product, _ in normalized_rows:
        available_qty = get_store_product_balance(pickup_station, product)
        total_req = Decimal(str(requested_by_product[product.pk]))
        if available_qty <= 0:
            raise ValidationError(
                f"{product.product_name} has no available balance in {pickup_station.store}."
            )
        if total_req > available_qty:
            raise ValidationError(
                f"Insufficient stock for {product.product_name} in {pickup_station.store}: "
                f"requested {total_req}, available {available_qty}."
            )

    effective_dt = transfer_date or timezone.now()
    creator = user if getattr(user, "is_authenticated", False) else None

    transfer_order = TransferOrder.objects.create(
        pickup_station=pickup_station,
        destination_station=destination_station,
        status=TransferOrder.STATUS_IN_TRANSIT,
        prepared_by=creator,
        created_at=effective_dt,
    )

    for product, qty in normalized_rows:
        unit_cost = get_active_cost_price(
            product=product,
            store=pickup_station,
            at_time=effective_dt,
            current_only=transfer_date is None,
        )

        line_item = TransferLineItem(
            transfer_order=transfer_order,
            product=product,
            transfer_quantity=qty,
            received_quantity=0,
            variance_quantity=0,
            status=TransferLineItem.STATUS_IN_TRANSIT,
        )
        line_item.full_clean()
        line_item.save()

        out_txn = InventoryTransaction(
            product=product,
            product_store=pickup_station,
            transaction_type=InventoryTransaction.TXN_OUT_TRANSFER,
            quantity=qty,
            unit_price=unit_cost,
            reference=f"{transfer_order.transfer_id} | {line_item.item_id}",
            notes=f"Out-transfer to {destination_station.store}",
            transaction_date=effective_dt,
            created_by=creator,
        )
        out_txn.save()

        line_item.outbound_transaction = out_txn
        line_item.outbound_txn_id = out_txn.transaction_id
        line_item.save(update_fields=["outbound_transaction", "outbound_txn_id"])

    return transfer_order


@transaction.atomic
def receive_transfer_item(
    *,
    line_item_id: int,
    received_qty: int,
    discrepancy_note: str = "",
    user=None,
    received_date=None,
) -> TransferLineItem:
    """
    Receives a TransferLineItem at `destination_station`, creates an
    'in-transfer' InventoryTransaction for `received_qty` (which allocates a
    second `Txn...` ID and adds to receiving store `InventoryStore.balance`),
    records variance/discrepancy details, and updates item & order statuses.
    """
    if received_qty is None or int(received_qty) < 0:
        raise ValidationError("Received quantity cannot be negative.")

    received_int = int(received_qty)
    effective_dt = received_date or timezone.now()
    actor = user if getattr(user, "is_authenticated", False) else None

    line_item = (
        TransferLineItem.objects.select_for_update()
        .select_related(
            "transfer_order",
            "transfer_order__pickup_station",
            "transfer_order__destination_station",
            "product",
        )
        .get(pk=line_item_id)
    )

    if line_item.status != TransferLineItem.STATUS_IN_TRANSIT:
        raise ValidationError(f"Item {line_item.item_id} has already been processed.")

    transfer_order = line_item.transfer_order
    dest_store = transfer_order.destination_station
    variance_qty, auto_reason = compute_transfer_variance(
        line_item.transfer_quantity,
        received_int,
    )

    in_txn = None
    in_txn_id = None
    if received_int > 0:
        unit_cost = get_active_cost_price(
            product=line_item.product,
            store=dest_store,
            at_time=effective_dt,
            current_only=received_date is None,
        )
        in_txn = InventoryTransaction(
            product=line_item.product,
            product_store=dest_store,
            transaction_type=InventoryTransaction.TXN_IN_TRANSFER,
            quantity=received_int,
            unit_price=unit_cost,
            reference=f"{transfer_order.transfer_id} | {line_item.item_id}",
            notes=(
                f"In-transfer from {transfer_order.pickup_station.store}"
                + (
                    f" | Discrepancy: {(discrepancy_note or '').strip() or auto_reason}"
                    if variance_qty != 0
                    else ""
                )
            ),
            transaction_date=effective_dt,
            created_by=actor,
        )
        in_txn.save()
        in_txn_id = in_txn.transaction_id

    line_item.received_quantity = received_int
    line_item.variance_quantity = variance_qty
    line_item.inbound_transaction = in_txn
    line_item.inbound_txn_id = in_txn_id

    if variance_qty != 0:
        line_item.status = TransferLineItem.STATUS_ACCEPTED_DISCREPANCY
        line_item.discrepancy_reason = (discrepancy_note or "").strip() or auto_reason
    else:
        line_item.status = TransferLineItem.STATUS_ACCEPTED_FULL
        line_item.discrepancy_reason = "None"

    line_item.full_clean()
    line_item.save(
        update_fields=[
            "received_quantity",
            "variance_quantity",
            "inbound_transaction",
            "inbound_txn_id",
            "status",
            "discrepancy_reason",
        ]
    )

    total_items = transfer_order.items.count()
    processed_items = transfer_order.items.exclude(
        status=TransferLineItem.STATUS_IN_TRANSIT
    ).count()

    if total_items > 0 and total_items == processed_items:
        transfer_order.status = TransferOrder.STATUS_COMPLETED
        if actor and not transfer_order.approved_by:
            transfer_order.approved_by = actor
            transfer_order.save(update_fields=["status", "approved_by"])
        else:
            transfer_order.save(update_fields=["status"])
    else:
        transfer_order.status = TransferOrder.STATUS_PARTIALLY_RECEIVED
        transfer_order.save(update_fields=["status"])

    return line_item

@transaction.atomic
def update_product_display_flags(
    *,
    product_id: int,
    is_publish: bool,
    is_featured: bool,
    featured_order: int = 0,
) -> Product:
    product = Product.objects.select_for_update().get(pk=product_id)

    if is_featured and not is_publish:
        raise ValidationError("Unpublished products cannot be marked as featured.")

    if is_featured:
        if featured_order not in range(1, Product.MAX_FEATURED_PRODUCTS + 1):
            raise ValidationError(
                f"Featured order must be between 1 and {Product.MAX_FEATURED_PRODUCTS}."
            )

        order_taken = (
            Product.objects.select_for_update()
            .filter(is_featured=True, featured_order=featured_order)
            .exclude(pk=product.pk)
            .exists()
        )
        if order_taken:
            raise ValidationError(
                f"Featured order #{featured_order} is already assigned to another product."
            )

        other_featured_count = (
            Product.objects.select_for_update()
            .filter(is_featured=True)
            .exclude(pk=product.pk)
            .count()
        )
        if other_featured_count >= Product.MAX_FEATURED_PRODUCTS:
            raise ValidationError(
                f"Only {Product.MAX_FEATURED_PRODUCTS} products can be featured at once. "
                "Unfeature one first."
            )

        product.is_publish = True
        product.is_featured = True
        product.featured_order = featured_order
    else:
        product.is_publish = is_publish
        product.is_featured = False
        product.featured_order = 0

    product.full_clean()
    product.save(update_fields=["is_publish", "is_featured", "featured_order"])
    return product

def _user_display(user) -> str:
    if not user:
        return "-"
    full_name = (user.get_full_name() or "").strip()
    return full_name or user.get_username() or str(user)


STORE_COLUMNS = [
    ("Store Name", lambda s: s.store),
    ("Status", lambda s: "Active" if s.is_active else "Inactive"),
    ("Created By", lambda s: _user_display(s.created_by)),
    ("Created Date", lambda s: s.created_date.strftime("%d/%m/%y %H:%M") if s.created_date else ""),
]

CATEGORY_COLUMNS = [
    ("Category Name", lambda c: c.category),
    ("Status", lambda c: "Active" if c.is_active else "Inactive"),
    ("Created By", lambda c: _user_display(c.created_by)),
    ("Created Date", lambda c: c.created_date.strftime("%d/%m/%y %H:%M") if c.created_date else ""),
]


def get_filtered_stores(*, q: str = "", status: str = ""):
    qs = Store.objects.select_related("created_by").order_by("store", "pk")
    q_clean = (q or "").strip()
    status_clean = (status or "").strip().lower()

    if q_clean:
        qs = qs.filter(Q(store__icontains=q_clean))
    if status_clean == "active":
        qs = qs.filter(is_active=True)
    elif status_clean == "inactive":
        qs = qs.filter(is_active=False)
    return qs


def get_filtered_categories(*, q: str = "", status: str = ""):
    qs = ProductCategory.objects.select_related("created_by").order_by("category", "pk")
    q_clean = (q or "").strip()
    status_clean = (status or "").strip().lower()

    if q_clean:
        qs = qs.filter(Q(category__icontains=q_clean))
    if status_clean == "active":
        qs = qs.filter(is_active=True)
    elif status_clean == "inactive":
        qs = qs.filter(is_active=False)
    return qs


def build_stores_workbook(queryset) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=queryset,
        sheet_title="Stores",
        columns=STORE_COLUMNS,
    )


def build_categories_workbook(queryset) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=queryset,
        sheet_title="Product Categories",
        columns=CATEGORY_COLUMNS,
    )

STAFF_DIRECTORY_COLUMNS = [
    ("Staff ID", lambda u: u.staff_id or "N/A"),
    ("First Name", lambda u: u.first_name),
    ("Last Name", lambda u: u.last_name),
    ("Email", lambda u: u.email),
    ("NIN", lambda u: u.NIN or "-"),
    ("Phone Number", lambda u: u.phone_number or "-"),
    ("Store", lambda u: u.store.store if getattr(u, "store", None) else "Unassigned"),
    ("Grade", lambda u: u.get_grade_display() if u.grade else "N/A"),
    ("Hire Date", lambda u: u.hire_date.strftime("%d/%m/%Y") if u.hire_date else "-"),
    ("Status", lambda u: u.status or ("Active" if u.is_active else "Inactive")),
    ("Active Login", lambda u: "Yes" if u.is_active else "No"),
]


def is_staff_admin(user) -> bool:
    return bool(user and user.is_authenticated and (user.is_staff or user.is_superuser))


def has_staff_list_access(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and (
            user.is_staff
            or user.is_superuser
            or getattr(user, "can_access_staff_list", False)
        )
    )


def get_filtered_staff(*, user, q: str = "", status: str = "", store_id: str = ""):
    user_store = getattr(user, "store", None)
    can_view_all = bool(
        getattr(user, "is_superuser", False)
        or getattr(user, "can_access_all_stores", False)
        or getattr(user, "can_switch_stores", False)
        or user_store is None
    )

    qs = User.objects.select_related("store").exclude(is_superuser=True)
    if not can_view_all:
        qs = qs.filter(store=user_store)

    store_clean = (store_id or "").strip()
    if store_clean and can_view_all:
        qs = qs.filter(store_id=store_clean)

    status_clean = (status or "").strip()
    if status_clean:
        qs = qs.filter(status=status_clean)

    q_clean = (q or "").strip()
    if q_clean:
        qs = (
            qs.annotate(
                hire_date_str=Cast("hire_date", CharField()),
                dob_str=Cast("dob", CharField()),
                exit_date_str=Cast("exit_date", CharField()),
            )
            .filter(
                Q(staff_id__icontains=q_clean)
                | Q(first_name__icontains=q_clean)
                | Q(last_name__icontains=q_clean)
                | Q(email__icontains=q_clean)
                | Q(phone_number__icontains=q_clean)
                | Q(NIN__icontains=q_clean)
                | Q(grade__icontains=q_clean)
                | Q(store__store__icontains=q_clean)
                | Q(hire_date_str__icontains=q_clean)
                | Q(dob_str__icontains=q_clean)
                | Q(exit_date_str__icontains=q_clean)
            )
            .distinct()
        )

    return qs.order_by("-date_joined", "-id")


def build_staff_workbook(queryset) -> BytesIO:
    return export_queryset_to_xlsx(
        queryset=queryset,
        sheet_title="Staff Directory",
        columns=STAFF_DIRECTORY_COLUMNS,
    )