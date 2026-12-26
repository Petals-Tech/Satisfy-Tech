import re
import io
from django.core.files.base import ContentFile
from PIL import Image
from decimal import Decimal
from django.core.exceptions import PermissionDenied, ValidationError
from collections.abc import Callable, Iterable, Sequence
from io import BytesIO
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from django.db.models import Q
from datetime import datetime, time
from django.utils import timezone
from .models import *
from access.models import *

def category_prefix(category_name: str | None) -> str:
    """Returns the first 3 alphabetic characters of a category name, uppercased."""
    letters_only = re.sub(r"[^A-Za-z]", "", category_name or "").upper()
    return (letters_only + "XXX")[:3]


def can_switch_stores(user) -> bool:
    """Returns True if the user can operate across multiple stores."""
    return bool(user and (user.is_superuser or getattr(user, "can_switch_stores", False)))


def resolve_user_store(user, requested_store=None):
    """
    Resolves the Store for a user action.
    Defaults to `user.store`; allows switching only when authorized.
    """
    if requested_store is not None:
        if can_switch_stores(user) or getattr(user, "store_id", None) == requested_store.id:
            return requested_store
        raise PermissionDenied("You do not have permission to operate on another store.")

    if getattr(user, "store", None) is not None:
        return user.store

    raise ValidationError(
        "No store is assigned to your user account. Please contact an administrator."
    )


def get_active_selling_price(
    product,
    store=None,
    at_time=None,
    current_only: bool = False,
) -> Decimal:
    """
    Retrieves the SCD Type 2 selling price (`product_selling_price`) for
    `product` across all stores.

    Always prioritizes `is_current=True, is_active=True` when `current_only=True`
    or `at_time is None`. When an explicit `at_time` is passed with
    `current_only=False`, checks point-in-time `valid_from`/`valid_to` first,
    then falls back to the current price and `product.unit_price`.
    """
    from .models import SellingPriceSCD2

    if not product:
        return Decimal("0.00")

    base_qs = SellingPriceSCD2.objects.filter(product=product)

    def _get_current_row():
        return (
            base_qs.filter(is_current=True, is_active=True)
            .only("product_selling_price")
            .order_by("-valid_from", "-id")
            .first()
        )

    if current_only or at_time is None:
        current_row = _get_current_row()
        if current_row is not None:
            return Decimal(str(current_row.product_selling_price))
        if current_only:
            return Decimal(str(getattr(product, "unit_price", Decimal("0.00")) or Decimal("0.00")))

    historical_row = (
        base_qs.filter(valid_from__lte=at_time)
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gt=at_time))
        .only("product_selling_price")
        .order_by("-valid_from", "-id")
        .first()
    )
    if historical_row is not None:
        return Decimal(str(historical_row.product_selling_price))

    current_row = _get_current_row()
    if current_row is not None:
        return Decimal(str(current_row.product_selling_price))

    return Decimal(str(getattr(product, "unit_price", Decimal("0.00")) or Decimal("0.00")))

def get_active_cost_price(
    product,
    store=None,
    at_time=None,
    current_only: bool = False,
) -> Decimal:
    """
    Retrieves the SCD Type 2 cost price (`product_cost_price`) for
    `product` across all stores.
    """
    from .models import CostPriceSCD2

    if not product:
        return Decimal("0.00")

    base_qs = CostPriceSCD2.objects.filter(product=product)

    def _get_current_row():
        return (
            base_qs.filter(is_current=True, is_active=True)
            .only("product_cost_price")
            .order_by("-valid_from", "-id")
            .first()
        )

    if current_only or at_time is None:
        current_row = _get_current_row()
        if current_row is not None:
            return Decimal(str(current_row.product_cost_price))
        if current_only:
            return Decimal(str(getattr(product, "cost_price", Decimal("0.00")) or Decimal("0.00")))

    historical_row = (
        base_qs.filter(valid_from__lte=at_time)
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gt=at_time))
        .only("product_cost_price")
        .order_by("-valid_from", "-id")
        .first()
    )
    if historical_row is not None:
        return Decimal(str(historical_row.product_cost_price))

    current_row = _get_current_row()
    if current_row is not None:
        return Decimal(str(current_row.product_cost_price))

    return Decimal(str(getattr(product, "cost_price", Decimal("0.00")) or Decimal("0.00")))


def compute_signed_delta(transaction_type: str, quantity: int, reverse: bool = False) -> int:
    """
    Signed stock delta:
    Inflows (+): BBF, purchase, return, in-transfer
    Outflows (-): Sales, out-transfer
    """
    from .models import InventoryTransaction

    qty = abs(int(quantity))
    if transaction_type in InventoryTransaction.INFLOW_TYPES:
        delta = qty
    elif transaction_type in InventoryTransaction.OUTFLOW_TYPES:
        delta = -qty
    else:
        delta = int(quantity)
    return -delta if reverse else delta


def generate_invoice_number(prefix="INV"):
    from .models import Invoice

    today_str = timezone.localdate().strftime("%Y%m%d")
    base = f"{prefix}-{today_str}-"
    last_inv = (
        Invoice.objects.filter(invoice_number__startswith=base)
        .order_by("-id")
        .first()
    )
    next_seq = 1
    if last_inv:
        try:
            next_seq = int(last_inv.invoice_number.rsplit("-", 1)[-1]) + 1
        except (ValueError, IndexError):
            next_seq = Invoice.objects.count() + 1
    return f"{base}{next_seq:04d}"


def _extract_inventory_store_qty(inv_store: InventoryStore | None) -> Decimal:
    if not inv_store:
        return Decimal("0")
    for attr in ("quantity", "balance", "available_quantity", "stock_quantity", "closing_balance"):
        if hasattr(inv_store, attr):
            val = getattr(inv_store, attr)
            if val is not None:
                return Decimal(str(val))
    return Decimal("0")


def get_store_product_balance(store: Store | None, product: Product | None) -> Decimal:
    if not store or not product:
        return Decimal("0")
    inv_store = InventoryStore.objects.filter(
        product_store=store,
        product=product,
    ).first()
    return _extract_inventory_store_qty(inv_store)


def get_available_products_for_store(store: Store | None):
    """
    Returns a list of dicts for products with balance > 0 in `store`:
    [{"id": ..., "label": ..., "available": "5"}]
    """
    if not store:
        return []

    qs = (
        InventoryStore.objects.select_related("product")
        .filter(product_store=store)
        .order_by("product__product_id", "product__product_name")
    )

    items = []
    seen_product_ids = set()
    for row in qs:
        prod = row.product
        if not prod or prod.pk in seen_product_ids:
            continue
        bal = _extract_inventory_store_qty(row)
        if bal > 0:
            seen_product_ids.add(prod.pk)
            qty_display = int(bal) if bal == bal.to_integral_value() else f"{bal:.3f}".rstrip("0").rstrip(".")
            items.append({
                "id": prod.pk,
                "label": f"{prod.product_id} - {prod.product_name} (Avail: {qty_display})",
                "available": str(bal),
            })
    return items

def parse_date_range(start_date_str: str | None, end_date_str: str | None):
    """
    Parses YYYY-MM-DD strings into timezone-aware start/end datetimes
    and returns normalized date strings for form persistence.
    """
    tz = timezone.get_current_timezone()
    start_dt = None
    end_dt = None
    clean_start = (start_date_str or "").strip()
    clean_end = (end_date_str or "").strip()

    if clean_start:
        try:
            d_start = datetime.strptime(clean_start, "%Y-%m-%d").date()
            start_dt = timezone.make_aware(datetime.combine(d_start, time.min), tz)
        except ValueError:
            clean_start = ""

    if clean_end:
        try:
            d_end = datetime.strptime(clean_end, "%Y-%m-%d").date()
            end_dt = timezone.make_aware(datetime.combine(d_end, time.max), tz)
        except ValueError:
            clean_end = ""

    return start_dt, end_dt, clean_start, clean_end


def resolve_report_store_filter(request, requested_store_id: str | None):
    """
    Applies store-level visibility rules if `can_switch_stores` exists,
    otherwise returns the requested store ID (or empty string for all stores).
    """
    store_id = (requested_store_id or "").strip()
    switcher = globals().get("can_switch_stores")
    if callable(switcher) and not switcher(request.user):
        if getattr(request.user, "store_id", None):
            return str(request.user.store_id)
    return store_id

def compute_transfer_variance(transfer_qty: int, received_qty: int) -> tuple[int, str]:
    """
    Returns (variance_qty, reason) for a transfer line item:
      - variance_qty < 0 -> 'Shortage'
      - variance_qty > 0 -> 'Overage'
      - variance_qty == 0 -> 'None'
    """
    sent = int(transfer_qty or 0)
    received = int(received_qty or 0)
    variance = received - sent
    if variance < 0:
        return variance, "Shortage"
    if variance > 0:
        return variance, "Overage"
    return 0, "None"


def get_transfer_available_products(store: Store | None):
    """
    Returns products with available stock > 0 in `store` for out-transfer selection.
    """
    return get_available_products_for_store(store)

def _sanitize_sheet_title(title: str) -> str:
    cleaned = re.sub(r"[\[\]:*?/\\]", "", (title or "Sheet").strip())
    return (cleaned or "Sheet")[:31]


def build_xlsx_workbook(
    *,
    sheet_title: str,
    headers: Sequence[str],
    rows: Iterable[Sequence[Any]],
    freeze_header: bool = True,
    auto_width: bool = True,
    max_col_width: int = 48,
) -> BytesIO:
    """Build an .xlsx workbook in memory from headers and row sequences."""
    wb = Workbook()
    ws = wb.active
    ws.title = _sanitize_sheet_title(sheet_title)

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")

    ws.append(list(headers))
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(vertical="center")

    col_widths = [len(str(h)) for h in headers]

    for row in rows:
        values = list(row)
        ws.append(values)
        if auto_width:
            for idx, val in enumerate(values):
                if idx >= len(col_widths):
                    col_widths.append(len(str(val or "")))
                else:
                    col_widths[idx] = max(col_widths[idx], len(str(val or "")))

    if freeze_header:
        ws.freeze_panes = "A2"

    if auto_width:
        for idx, width in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = min(max(width + 3, 12), max_col_width)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def export_queryset_to_xlsx(
    *,
    queryset: Iterable[Any],
    sheet_title: str,
    columns: Sequence[tuple[str, Callable[[Any], Any]]],
) -> BytesIO:
    """Map ORM objects through (header, extractor) pairs into an .xlsx BytesIO."""
    headers = [header for header, _ in columns]
    rows = ([extractor(obj) for _, extractor in columns] for obj in queryset)
    return build_xlsx_workbook(sheet_title=sheet_title, headers=headers, rows=rows)

STAFF_PERMISSION_FIELDS = [
    ("Staff & Store Access", [
        "can_access_staff_list",
        "can_switch_stores",
        "can_access_all_stores",
    ]),
    ("Stock & Reports", [
        "can_access_stock_reports",
        "can_access_inventory_balance",
        "can_access_inventory_movement",
        "can_access_inventory_summary",
        "can_access_inventory_transfer",
        "can_access_inventory_history",
    ]),
    ("Sales & Invoicing", [
        "can_access_sales_invoicing",
        "can_access_customer_invoice",
        "can_access_invoice_history",
        "can_access_product_profit",
    ]),
    ("Pricing (SCD2)", [
        "can_access_pricing",
        "can_access_selling_price",
        "can_access_cost_price",
    ]),
    ("Catalog & Inquiries", [
        "can_access_catalog_setup",
        "can_access_product_setup",
        "can_access_product_list",
        "can_access_store_setup",
        "can_access_product_category_setup",
        "can_access_inquiries",
    ]),
]