import logging
import requests # <--- Make sure to import this at the top
import concurrent.futures # <-- Add this to the top of your views.py
import json # Ensure this is at the top of views.py
from io import BytesIO
from decimal import Decimal
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q, Count, Sum
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth import get_user_model
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.urls import reverse

from .forms import *
from .models import *
from access.models import *
from .service import *
from .utils import *

logger = logging.getLogger(__name__)

User = get_user_model()
'''
def home(request):
    
    return render(request, 'index.html')
    
'''

def _extract_properties_from_post(request) -> list[tuple[str, str]]:
    names = request.POST.getlist("property_name")
    values = request.POST.getlist("property_value")
    return list(zip(names, values))


@login_required(login_url="login")
def product_create_or_edit(request, pk=None):
    product = get_object_or_404(Product, pk=pk) if pk else None
    is_edit = product is not None
    success_message = None
    error_message = None
    reset_properties = False

    if request.method == "POST":
        form = ProductForm(request.POST, request.FILES, instance=product)
        if form.is_valid():
            try:
                saved_product = save_product_with_details(
                    category=form.cleaned_data["category"],
                    product_name=form.cleaned_data["product_name"],
                    product_description=form.cleaned_data.get("product_description"),
                    unit_price=form.cleaned_data.get("unit_price") or Decimal("0.00"),
                    user=request.user,
                    product=product,
                    properties=_extract_properties_from_post(request),
                    image_files=form.cleaned_data.get("images") or [],
                )
                if is_edit:
                    success_message = (
                        f"Product {saved_product.product_id} updated successfully."
                    )
                    product = saved_product
                    form = ProductForm(instance=product)
                else:
                    success_message = (
                        f"Product {saved_product.product_id} created successfully."
                    )
                    product = None
                    is_edit = False
                    form = ProductForm()
                    reset_properties = True
            except ValidationError as exc:
                error_message = "; ".join(exc.messages)
        else:
            error_message = "Please correct the errors below."
    else:
        form = ProductForm(instance=product)

    context = {
        "form": form,
        "product": product,
        "is_edit": is_edit,
        "reset_properties": reset_properties,
        "existing_properties": (
            [] if reset_properties else (product.properties.all() if product else [])
        ),
        "existing_images": (
            [] if reset_properties else (product.images.all() if product else [])
        ),
        "success_message": success_message,
        "error_message": error_message,
    }

    if request.headers.get("HX-Request"):
        return render(request, "partials/product_form_partial.html", context)
    return render(request, "pages/product_form.html", context)

def _get_filtered_products(request):
    q = (request.GET.get("q") or request.POST.get("q") or "").strip()
    selected_category = (
        request.GET.get("category") or request.POST.get("category") or ""
    ).strip()

    qs = (
        Product.objects.select_related("category")
        .prefetch_related("properties", "images")
        .order_by("product_id", "product_name")
    )
    if q:
        qs = qs.filter(product_name__icontains=q) | qs.filter(product_id__icontains=q)
    if selected_category:
        qs = qs.filter(category_id=selected_category)

    return qs, q, selected_category


@login_required(login_url="login")
def products_export_excel(request):
    q = (request.GET.get("q") or "").strip()
    category_id = (request.GET.get("category") or "").strip()

    products = get_filtered_products(q=q, category_id=category_id)
    buf = build_products_workbook(products)
    return _xlsx_response(buf, "products_catalog")


@login_required(login_url="login")
def product_list(request):
    q = (request.GET.get("q") or request.POST.get("q") or "").strip()
    selected_category = (
        request.GET.get("category") or request.POST.get("category") or ""
    ).strip()

    products_qs = get_filtered_products(q=q, category_id=selected_category)
    paginator, page_obj = paginate_queryset(
        products_qs,
        request.GET.get("page"),
        per_page=10,
    )

    categories = ProductCategory.objects.order_by("category")
    featured_count = Product.objects.filter(is_featured=True).count()

    context = {
        "products": page_obj,
        "page_obj": page_obj,
        "paginator": paginator,
        "categories": categories,
        "q": q,
        "selected_category": selected_category,
        "featured_count": featured_count,
    }
    if request.headers.get("HX-Request"):
        return render(request, "partials/product_table_partial.html", context)
    return render(request, "pages/product_list.html", context)


@login_required(login_url="login")
@require_POST
def product_toggle_flags(request, pk: int):
    product = get_object_or_404(Product, pk=pk)
    is_publish = request.POST.get("is_publish") == "on"
    is_featured = request.POST.get("is_featured") == "on"
    try:
        featured_order = int(request.POST.get("featured_order") or 0)
    except ValueError:
        featured_order = 0

    error_message = None
    try:
        update_product_display_flags(
            product_id=product.pk,
            is_publish=is_publish,
            is_featured=is_featured,
            featured_order=featured_order,
        )
    except ValidationError as exc:
        error_message = exc.messages[0] if exc.messages else str(exc)

    q = (request.GET.get("q") or request.POST.get("q") or "").strip()
    selected_category = (
        request.GET.get("category") or request.POST.get("category") or ""
    ).strip()

    products_qs = get_filtered_products(q=q, category_id=selected_category)
    paginator, page_obj = paginate_queryset(
        products_qs,
        request.GET.get("page") or request.POST.get("page"),
        per_page=10,
    )
    featured_count = Product.objects.filter(is_featured=True).count()

    return render(
        request,
        "partials/product_table_partial.html",
        {
            "products": page_obj,
            "page_obj": page_obj,
            "paginator": paginator,
            "q": q,
            "selected_category": selected_category,
            "featured_count": featured_count,
            "flag_error": error_message,
        },
    )


@login_required(login_url="login")
def product_detail(request, pk):
    product = get_object_or_404(
        Product.objects.select_related("category").prefetch_related("properties", "images"),
        pk=pk,
    )
    scd_selling_price = get_active_selling_price(product=product, current_only=True)
    has_scd_price = SellingPriceSCD2.objects.filter(
        product=product,
        is_current=True,
        is_active=True,
    ).exists()
    images = list(product.images.all())

    context = {
        "product": product,
        "current_price": scd_selling_price,
        "scd_selling_price": scd_selling_price,
        "has_scd_price": has_scd_price,
        "images": images,
        "properties": product.properties.all(),
    }
    if request.headers.get("HX-Request"):
        return render(request, "partials/product_detail_drawer.html", context)
    return render(request, "pages/product_detail.html", context)

@login_required(login_url="login")
def selling_price_manage(request):
    success_message = None
    error_message = None
    open_modal = False

    if request.method == "POST":
        form = SellingPriceSCD2Form(request.POST, user=request.user)
        if form.is_valid():
            try:
                price_obj = set_selling_price_scd2(
                    product=form.cleaned_data["product"],
                    product_selling_price=form.cleaned_data["product_selling_price"],
                    user=request.user,
                    valid_from=form.cleaned_data.get("valid_from"),
                )
                success_message = (
                    f"New selling price ({price_obj.product_selling_price}) set for "
                    f"{price_obj.product.product_name} across all stores; previous price closed."
                )
                form = SellingPriceSCD2Form(user=request.user)
            except (ValidationError, PermissionDenied) as exc:
                error_message = "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
                open_modal = True
        else:
            error_message = "Please fix the pricing form errors."
            open_modal = True
    else:
        form = SellingPriceSCD2Form(user=request.user)

    q = (request.GET.get("q") or "").strip()
    status = (request.GET.get("status") or "").strip()

    prices_qs = get_filtered_selling_prices(q=q, status=status)
    paginator, page_obj = paginate_queryset(prices_qs, request.GET.get("page"), per_page=10)

    context = {
        "form": form,
        "price_history": page_obj,
        "page_obj": page_obj,
        "paginator": paginator,
        "q": q,
        "selected_status": status,
        "success_message": success_message,
        "error_message": error_message,
        "open_modal": open_modal,
    }
    if request.headers.get("HX-Request"):
        return render(request, "partials/selling_price_partial.html", context)
    return render(request, "pages/selling_price.html", context)


@login_required(login_url="login")
def selling_price_export_excel(request):
    prices_qs = get_filtered_selling_prices(
        q=request.GET.get("q", ""),
        status=request.GET.get("status", ""),
    )
    buf = build_selling_prices_workbook(prices_qs)
    return _xlsx_response(buf, "selling_prices_scd2")

@login_required(login_url="login")
def cost_price_manage(request):
    success_message = None
    error_message = None
    open_modal = False

    if request.method == "POST":
        form = CostPriceSCD2Form(request.POST, user=request.user)
        if form.is_valid():
            try:
                cost_obj = set_cost_price_scd2(
                    product=form.cleaned_data["product"],
                    product_cost_price=form.cleaned_data["product_cost_price"],
                    user=request.user,
                    valid_from=form.cleaned_data.get("valid_from"),
                )
                success_message = (
                    f"New cost price ({cost_obj.product_cost_price}) set for "
                    f"{cost_obj.product.product_name} across all stores; previous cost price closed."
                )
                form = CostPriceSCD2Form(user=request.user)
            except (ValidationError, PermissionDenied) as exc:
                error_message = "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
                open_modal = True
        else:
            error_message = "Please fix the cost pricing form errors."
            open_modal = True
    else:
        form = CostPriceSCD2Form(user=request.user)

    q = (request.GET.get("q") or "").strip()
    status = (request.GET.get("status") or "").strip()

    costs_qs = get_filtered_cost_prices(q=q, status=status)
    paginator, page_obj = paginate_queryset(costs_qs, request.GET.get("page"), per_page=10)

    context = {
        "form": form,
        "cost_history": page_obj,
        "page_obj": page_obj,
        "paginator": paginator,
        "q": q,
        "selected_status": status,
        "success_message": success_message,
        "error_message": error_message,
        "open_modal": open_modal,
    }
    if request.headers.get("HX-Request"):
        return render(request, "partials/cost_price_partial.html", context)
    return render(request, "pages/cost_price.html", context)


@login_required(login_url="login")
def cost_price_export_excel(request):
    costs_qs = get_filtered_cost_prices(
        q=request.GET.get("q", ""),
        status=request.GET.get("status", ""),
    )
    buf = build_cost_prices_workbook(costs_qs)
    return _xlsx_response(buf, "cost_prices_scd2")

@login_required(login_url="login")
def transaction_price_lookup(request):
    product_id = request.GET.get("product") or request.POST.get("product")
    txn_type = (
        request.GET.get("transaction_type")
        or request.POST.get("transaction_type")
        or InventoryTransaction.TXN_SALES
    )

    product = Product.objects.filter(pk=product_id).first() if product_id else None
    price = Decimal("0.00")
    if product:
        if txn_type == InventoryTransaction.TXN_SALES:
            price = get_active_selling_price(product=product, current_only=True)
        else:
            price = product.unit_price or Decimal("0.00")

    return render(
        request,
        "partials/unit_price_field.html",
        {
            "price": price,
            "is_sales": txn_type == InventoryTransaction.TXN_SALES,
            "product": product,
        },
    )


@login_required(login_url="login")
def transaction_create(request):
    success_message = None
    error_message = None
    open_modal = False
    active_store = getattr(request.user, "store", None)
    can_switch = can_switch_stores(request.user)

    if request.method == "POST":
        form = InventoryTransactionForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            try:
                txn = record_inventory_transaction(
                    product=form.cleaned_data["product"],
                    transaction_type=form.cleaned_data["transaction_type"],
                    quantity=form.cleaned_data["quantity"],
                    user=request.user,
                    requested_store=form.cleaned_data.get("product_store"),
                    unit_price=form.cleaned_data.get("unit_price"),
                    reference=form.cleaned_data.get("reference"),
                    notes=form.cleaned_data.get("notes"),
                    transaction_date=form.cleaned_data.get("transaction_date"),
                )
                success_message = (
                    f"Transaction {txn.transaction_id} ({txn.transaction_type}) recorded for "
                    f"{txn.product.product_name} at {txn.product_store.store} @ {txn.unit_price}."
                )
                form = InventoryTransactionForm(user=request.user)
            except (ValidationError, PermissionDenied) as exc:
                error_message = "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
                open_modal = True
        else:
            error_message = "Please check the transaction details."
            open_modal = True
    else:
        form = InventoryTransactionForm(user=request.user)

    store_param = (request.GET.get("store") or "").strip()
    q = (request.GET.get("q") or "").strip()
    txn_type = (request.GET.get("type") or "").strip()

    txns_qs = get_filtered_transactions(
        user=request.user,
        active_store=active_store,
        can_switch=can_switch,
        store_param=store_param,
        q=q,
        txn_type=txn_type,
    )
    paginator, page_obj = paginate_queryset(txns_qs, request.GET.get("page"), per_page=10)

    stores = Store.objects.filter(is_active=True).order_by("store")
    if not can_switch and active_store:
        stores = stores.filter(pk=active_store.pk)

    context = {
        "form": form,
        "active_store": active_store,
        "can_switch_stores": can_switch,
        "stores": stores,
        "selected_store": store_param,
        "q": q,
        "selected_type": txn_type,
        "recent_transactions": page_obj,
        "page_obj": page_obj,
        "paginator": paginator,
        "success_message": success_message,
        "error_message": error_message,
        "open_modal": open_modal,
    }

    if request.headers.get("HX-Request"):
        response = render(request, "partials/transaction_workspace_partial.html", context)
        if success_message:
            response["HX-Trigger"] = "transactionRecorded"
        return response
    return render(request, "pages/transaction_form.html", context)


@login_required(login_url="login")
def transaction_export_excel(request):
    active_store = getattr(request.user, "store", None)
    can_switch = can_switch_stores(request.user)

    txns_qs = get_filtered_transactions(
        user=request.user,
        active_store=active_store,
        can_switch=can_switch,
        store_param=request.GET.get("store", ""),
        q=request.GET.get("q", ""),
        txn_type=request.GET.get("type", ""),
    )
    buf = build_transactions_workbook(txns_qs)
    return _xlsx_response(buf, "inventory_transactions")

def get_filtered_transactions(
    *,
    user,
    active_store=None,
    can_switch: bool = False,
    store_param: str = "",
    q: str = "",
    txn_type: str = "",
):
    qs = InventoryTransaction.objects.select_related(
        "product", "product_store", "created_by"
    ).order_by("-transaction_date", "-pk")

    store_clean = (store_param or "").strip()
    q_clean = (q or "").strip()
    type_clean = (txn_type or "").strip()

    if active_store and not can_switch:
        qs = qs.filter(product_store=active_store)
    elif store_clean:
        qs = qs.filter(product_store_id=store_clean)

    if type_clean:
        qs = qs.filter(transaction_type__iexact=type_clean)

    if q_clean:
        qs = qs.filter(
            Q(transaction_id__icontains=q_clean)
            | Q(product__product_id__icontains=q_clean)
            | Q(product__product_name__icontains=q_clean)
            | Q(reference__icontains=q_clean)
        )

    return qs

def _xlsx_response(buf: BytesIO, prefix: str) -> HttpResponse:
    stamp = timezone.localtime(timezone.now()).strftime("%Y%m%d_%H%M")
    filename = f"{prefix}_{stamp}.xlsx"
    response = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required(login_url="login")
def inventory_store_list(request):
    can_switch = can_switch_stores(request.user)
    balances, store_id, q = get_filtered_store_balances(
        user=request.user,
        can_switch=can_switch,
        store_id=request.GET.get("store", ""),
        q=request.GET.get("q", ""),
    )

    if request.GET.get("export") == "excel":
        return inventory_store_export_excel(request)

    paginator, page_obj = paginate_queryset(balances, request.GET.get("page"), per_page=3)

    stores = Store.objects.filter(is_active=True)
    if not can_switch and getattr(request.user, "store_id", None):
        stores = stores.filter(pk=request.user.store_id)

    context = {
        "balances": page_obj,
        "page_obj": page_obj,
        "paginator": paginator,
        "stores": stores,
        "selected_store": store_id,
        "q": q,
        "can_switch_stores": can_switch,
    }
    if request.headers.get("HX-Request"):
        return render(request, "partials/inventory_store_table_partial.html", context)
    return render(request, "pages/inventory_store_list.html", context)


@login_required(login_url="login")
def inventory_store_export_excel(request):
    can_switch = can_switch_stores(request.user)
    balances, _, _ = get_filtered_store_balances(
        user=request.user,
        can_switch=can_switch,
        store_id=request.GET.get("store", ""),
        q=request.GET.get("q", ""),
    )
    buf = build_store_balances_workbook(balances)
    return _xlsx_response(buf, "store_inventory_balances")


@login_required(login_url="login")
def inventory_store_summary(request):
    can_switch = can_switch_stores(request.user)
    balances, store_id, q = get_filtered_store_balances(
        user=request.user,
        can_switch=can_switch,
        store_id=request.GET.get("store", ""),
        q=request.GET.get("q", ""),
    )

    total_records = balances.count()
    zero_or_negative_count = balances.filter(balance__lte=0).count()
    total_units = balances.aggregate(total=Sum("balance"))["total"] or 0

    return JsonResponse({
        "can_switch_stores": can_switch,
        "store_id": store_id,
        "q": q,
        "total_records": total_records,
        "zero_or_negative_count": zero_or_negative_count,
        "total_units": total_units,
    })


@login_required(login_url="login")
def products_export_excel(request):
    q = (request.GET.get("q") or "").strip()
    category_id = (request.GET.get("category") or "").strip()

    products = Product.objects.select_related("category").order_by("product_id")
    if category_id:
        products = products.filter(category_id=category_id)
    if q:
        products = products.filter(
            Q(product_id__icontains=q) | Q(product_name__icontains=q)
        )

    buf = build_products_workbook(products)
    return _xlsx_response(buf, "products_catalog")


@login_required(login_url="login")
def inquiries_export_excel(request):
    status = (request.GET.get("status") or "").strip()
    q = (request.GET.get("q") or "").strip()

    inquiries = ServiceInquiry.objects.annotate(remarks_count=Count("remarks"))
    if status == "pending":
        inquiries = inquiries.filter(is_action=False)
    elif status == "actioned":
        inquiries = inquiries.filter(is_action=True)
    if q:
        inquiries = inquiries.filter(
            Q(full_name__icontains=q)
            | Q(contact__icontains=q)
            | Q(service_category__icontains=q)
        )

    buf = build_inquiries_workbook(inquiries)
    return _xlsx_response(buf, "service_inquiries")

def _build_master_context(
    *,
    request,
    mode: str,
    form,
    success_message=None,
    error_message=None,
    open_modal: bool = False,
):
    q = (request.GET.get("q") or request.POST.get("q") or "").strip()
    status = (request.GET.get("status") or request.POST.get("status") or "").strip()

    if mode == "store":
        qs = get_filtered_stores(q=q, status=status)
        paginator, page_obj = paginate_queryset(qs, request.GET.get("page"), per_page=10)
        return {
            "form": form,
            "title": "Stores",
            "modal_title": "Add Store",
            "submit_label": "Save Store",
            "add_button_label": "+ Add Store",
            "list_heading": "Existing Stores",
            "empty_message": "No stores yet.",
            "name_header": "Store Name",
            "message": success_message,
            "success_message": success_message,
            "error_message": error_message,
            "open_modal": open_modal,
            "mode": "store",
            "stores": page_obj,
            "page_obj": page_obj,
            "paginator": paginator,
            "q": q,
            "selected_status": status,
            "list_url": reverse("inventory:store_create"),
            "export_url": reverse("inventory:store_export_excel"),
        }

    qs = get_filtered_categories(q=q, status=status)
    paginator, page_obj = paginate_queryset(qs, request.GET.get("page"), per_page=10)
    return {
        "form": form,
        "title": "Product Categories",
        "modal_title": "Add Product Category",
        "submit_label": "Save Category",
        "add_button_label": "+ Add Category",
        "list_heading": "Existing Categories",
        "empty_message": "No categories yet.",
        "name_header": "Category Name",
        "message": success_message,
        "success_message": success_message,
        "error_message": error_message,
        "open_modal": open_modal,
        "mode": "category",
        "categories": page_obj,
        "page_obj": page_obj,
        "paginator": paginator,
        "q": q,
        "selected_status": status,
        "list_url": reverse("inventory:category_create"),
        "export_url": reverse("inventory:category_export_excel"),
    }


@login_required(login_url="login")
def store_create(request):
    success_message = None
    error_message = None
    open_modal = False

    if request.method == "POST":
        form = StoreForm(request.POST)
        if form.is_valid():
            s = form.save(commit=False)
            s.created_by = request.user
            s.save()
            success_message = f"Store '{s.store}' created."
            form = StoreForm()
        else:
            error_message = "Please check the store details."
            open_modal = True
    else:
        form = StoreForm()

    context = _build_master_context(
        request=request,
        mode="store",
        form=form,
        success_message=success_message,
        error_message=error_message,
        open_modal=open_modal,
    )
    if request.headers.get("HX-Request"):
        return render(request, "partials/simple_master_partial.html", context)
    return render(request, "pages/simple_master_form.html", context)


@login_required(login_url="login")
@require_POST
def store_toggle_active(request, pk):
    store_obj = get_object_or_404(Store, pk=pk)
    store_obj.is_active = not store_obj.is_active
    store_obj.save(update_fields=["is_active"])

    status_label = "Active" if store_obj.is_active else "Inactive"
    success_message = f"Store '{store_obj.store}' marked as {status_label}."

    if request.headers.get("HX-Request"):
        context = _build_master_context(
            request=request,
            mode="store",
            form=StoreForm(),
            success_message=success_message,
        )
        return render(request, "partials/simple_master_partial.html", context)
    return redirect("inventory:store_create")


@login_required(login_url="login")
def store_export_excel(request):
    qs = get_filtered_stores(
        q=request.GET.get("q", ""),
        status=request.GET.get("status", ""),
    )
    buf = build_stores_workbook(qs)
    return _xlsx_response(buf, "stores")


@login_required(login_url="login")
def category_create(request):
    success_message = None
    error_message = None
    open_modal = False
    is_quick_create = request.headers.get("X-Quick-Category") == "1"

    if request.method == "POST":
        form = ProductCategoryForm(request.POST)
        if form.is_valid():
            c = form.save(commit=False)
            c.created_by = request.user
            c.save()

            if is_quick_create:
                return JsonResponse(
                    {
                        "id": c.pk,
                        "name": c.category,
                        "message": f"Category '{c.category}' created.",
                    },
                    status=201,
                )

            success_message = f"Category '{c.category}' created."
            form = ProductCategoryForm()
        else:
            if is_quick_create:
                return JsonResponse(
                    {
                        "errors": form.errors,
                        "message": "Please check the category details.",
                    },
                    status=400,
                )
            error_message = "Please check the category details."
            open_modal = True
    else:
        form = ProductCategoryForm()

    context = _build_master_context(
        request=request,
        mode="category",
        form=form,
        success_message=success_message,
        error_message=error_message,
        open_modal=open_modal,
    )
    if request.headers.get("HX-Request"):
        return render(request, "partials/simple_master_partial.html", context)
    return render(request, "pages/simple_master_form.html", context)

@login_required(login_url="login")
@require_POST
def category_toggle_active(request, pk):
    category_obj = get_object_or_404(ProductCategory, pk=pk)
    category_obj.is_active = not category_obj.is_active
    category_obj.save(update_fields=["is_active"])

    status_label = "Active" if category_obj.is_active else "Inactive"
    success_message = f"Category '{category_obj.category}' marked as {status_label}."

    if request.headers.get("HX-Request"):
        context = _build_master_context(
            request=request,
            mode="category",
            form=ProductCategoryForm(),
            success_message=success_message,
        )
        return render(request, "partials/simple_master_partial.html", context)
    return redirect("inventory:category_create")


@login_required(login_url="login")
def category_export_excel(request):
    qs = get_filtered_categories(
        q=request.GET.get("q", ""),
        status=request.GET.get("status", ""),
    )
    buf = build_categories_workbook(qs)
    return _xlsx_response(buf, "product_categories")

@login_required(login_url="login")
def invoice_store_products(request):
    store_id = (request.GET.get("store_id") or "").strip()
    if not store_id:
        return JsonResponse({"products": []})
    store = get_object_or_404(Store, pk=store_id)
    return JsonResponse({"products": get_available_products_for_store(store)})


@login_required(login_url="login")
def invoice_price_lookup(request):
    product_id = request.GET.get("product_id")
    store_id = request.GET.get("store_id")
    if not product_id:
        return JsonResponse({"unit_price": "0.00", "available": "0"})
    product = get_object_or_404(Product, pk=product_id)
    price = get_active_selling_price(product=product, current_only=True)
    available = (
        get_store_product_balance(get_object_or_404(Store, pk=store_id), product)
        if store_id
        else Decimal("0")
    )
    return JsonResponse({
        "unit_price": f"{Decimal(str(price)):.2f}",
        "available": str(available),
    })


@login_required(login_url="login")
def invoice_create(request):
    initial_store = getattr(request.user, "store", None)
    recent_invoices = (
        Invoice.objects.select_related("store")
        .prefetch_related("lines__product")[:15]
    )

    if request.method == "POST":
        header_form = InvoiceHeaderForm(request.POST, user=request.user)
        line_formset = InvoiceLineFormSet(request.POST, prefix="lines")

        if header_form.is_valid() and line_formset.is_valid():
            store = header_form.cleaned_data["store"]
            available_ids = {
                item["id"] for item in get_available_products_for_store(store)
            }

            lines_data = []
            stock_error = None

            for form in line_formset:
                if form.cleaned_data.get("DELETE"):
                    continue

                product = form.cleaned_data.get("product")
                quantity = form.cleaned_data.get("quantity")
                discount = form.cleaned_data.get("discount") or Decimal("0.00")

                if product or quantity or discount:
                    if not product or not quantity or quantity <= 0:
                        stock_error = (
                            "Each added line item must select a product and enter a quantity above 0."
                        )
                        break
                    if discount < 0:
                        stock_error = f"Discount for {product.product_name} cannot be negative."
                        break
                    if product.pk not in available_ids:
                        stock_error = (
                            f"{product.product_name} has no available balance in {store.store}."
                        )
                        break

                    lines_data.append({
                        "product": product,
                        "quantity": quantity,
                        "discount": discount,
                    })

            if stock_error:
                messages.error(request, stock_error)
            elif not lines_data:
                messages.warning(request, "Please add at least one product line item.")
            else:
                try:
                    invoice = create_customer_invoice(
                        store=store,
                        customer_name=header_form.cleaned_data["customer_name"],
                        customer_phone=header_form.cleaned_data.get("customer_phone", ""),
                        customer_email=header_form.cleaned_data.get("customer_email", ""),
                        invoice_date=header_form.cleaned_data.get("invoice_date"),
                        notes=header_form.cleaned_data.get("notes", ""),
                        lines_data=lines_data,
                        user=request.user,
                    )
                    messages.success(
                        request,
                        f"Invoice {invoice.invoice_number} created and synchronized with store sales & inventory.",
                    )
                    return redirect("inventory:invoice_detail", pk=invoice.pk)
                except Exception as exc:
                    messages.error(request, f"Could not create invoice: {exc}")
        else:
            messages.warning(request, "Please correct the highlighted invoice fields.")
    else:
        header_form = InvoiceHeaderForm(user=request.user)
        line_formset = InvoiceLineFormSet(prefix="lines")

    return render(
        request,
        "pages/invoice_form.html",
        {
            "header_form": header_form,
            "line_formset": line_formset,
            "recent_invoices": recent_invoices,
            "active_store": initial_store,
        },
    )

'''
@login_required(login_url="login")
def invoice_list(request):
    invoices = Invoice.objects.select_related("store").prefetch_related("lines__product")
    return render(request, "pages/invoice_list.html", {"invoices": invoices})
    
'''

@login_required(login_url="login")
def invoice_list(request):
    stores = Store.objects.order_by("store")
    selected_store_id = (request.GET.get("store") or "").strip()
    customer_query = (request.GET.get("customer") or "").strip()

    start_dt, end_dt, clean_start, clean_end = parse_date_range(
        request.GET.get("start_date"),
        request.GET.get("end_date"),
    )

    invoices = get_filtered_invoices(
        store_id=selected_store_id,
        customer_query=customer_query,
        start_dt=start_dt,
        end_dt=end_dt,
    )

    if request.GET.get("export") == "excel":
        return invoice_export_excel(request)

    totals = summarize_invoices(invoices)
    paginator, page_obj = paginate_queryset(
        invoices,
        request.GET.get("page"),
        per_page=10,
    )

    context = {
        "invoices": page_obj,
        "page_obj": page_obj,
        "paginator": paginator,
        "totals": totals,
        "stores": stores,
        "selected_store_id": selected_store_id,
        "customer_query": customer_query,
        "start_date": clean_start,
        "end_date": clean_end,
    }
    if request.headers.get("HX-Request"):
        return render(request, "partials/invoice_list_table.html", context)
    return render(request, "pages/invoice_list.html", context)


@login_required(login_url="login")
def invoice_export_excel(request):
    selected_store_id = (request.GET.get("store") or "").strip()
    customer_query = (request.GET.get("customer") or "").strip()

    start_dt, end_dt, _, _ = parse_date_range(
        request.GET.get("start_date"),
        request.GET.get("end_date"),
    )

    invoices = get_filtered_invoices(
        store_id=selected_store_id,
        customer_query=customer_query,
        start_dt=start_dt,
        end_dt=end_dt,
    )
    buf = build_invoices_workbook(invoices)
    return _xlsx_response(buf, "customer_invoices")

@login_required(login_url="login")
def invoice_detail(request, pk):
    invoice = get_object_or_404(
        Invoice.objects.select_related("store", "created_by").prefetch_related(
            "lines__product",
            "lines__inventory_transaction",
        ),
        pk=pk,
    )
    return render(request, "pages/invoice_detail.html", {"invoice": invoice})

@login_required(login_url="login")
def invoice_product_profit(request):
    stores = Store.objects.order_by("store")
    selected_store_id = (request.GET.get("store") or "").strip()
    search_query = (request.GET.get("q") or "").strip()
    start_dt, end_dt, clean_start, clean_end = parse_date_range(
        request.GET.get("start_date"),
        request.GET.get("end_date"),
    )

    if request.GET.get("export") == "excel":
        return invoice_product_profit_export_excel(request)

    product_rows, totals = get_invoice_product_profit_rows(
        store_id=selected_store_id,
        search_query=search_query,
        start_dt=start_dt,
        end_dt=end_dt,
    )

    paginator, page_obj = paginate_queryset(
        product_rows,
        request.GET.get("page"),
        per_page=10,
    )

    context = {
        "product_rows": page_obj,
        "page_obj": page_obj,
        "paginator": paginator,
        "totals": totals,
        "stores": stores,
        "selected_store_id": selected_store_id,
        "search_query": search_query,
        "start_date": clean_start,
        "end_date": clean_end,
    }
    if request.headers.get("HX-Request"):
        return render(request, "partials/invoice_product_profit_table.html", context)
    return render(request, "pages/invoice_product_profit.html", context)


@login_required(login_url="login")
def invoice_product_profit_export_excel(request):
    selected_store_id = (request.GET.get("store") or "").strip()
    search_query = (request.GET.get("q") or "").strip()
    start_dt, end_dt, _, _ = parse_date_range(
        request.GET.get("start_date"),
        request.GET.get("end_date"),
    )

    product_rows, _ = get_invoice_product_profit_rows(
        store_id=selected_store_id,
        search_query=search_query,
        start_dt=start_dt,
        end_dt=end_dt,
    )
    buf = build_invoice_product_profit_workbook(product_rows)
    return _xlsx_response(buf, "profit_by_product")

@login_required(login_url="login")
@require_POST
def invoice_delete(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    inv_num = invoice.invoice_number
    try:
        delete_customer_invoice(invoice)
        messages.success(request, f"Invoice {inv_num} deleted and store stock balances recalculated.")
    except Exception as exc:
        messages.error(request, f"Unable to delete invoice {inv_num}: {exc}")
    return redirect("inventory:invoice_list")

'''
@login_required
def invoice_price_lookup(request):
    product_id = request.GET.get("product_id")
    if not product_id:
        return JsonResponse({"unit_price": "0.00"})
    product = get_object_or_404(Product, pk=product_id)
    price = get_active_selling_price(product=product, current_only=True)
    return JsonResponse({"unit_price": f"{Decimal(str(price)):.2f}"})

'''

@login_required(login_url="login")
def daily_inventory_summary(request):
    store_id = resolve_report_store_filter(request, request.GET.get("store"))
    q = (request.GET.get("q") or "").strip()
    start_date = (request.GET.get("start_date") or "").strip()
    end_date = (request.GET.get("end_date") or "").strip()

    summary = get_daily_inventory_summary(
        store_id=store_id,
        product_query=q,
        start_date=start_date,
        end_date=end_date,
    )

    if request.GET.get("export") == "excel":
        return daily_inventory_summary_export_excel(request)

    paginator, page_obj = paginate_queryset(
        summary["rows"],
        request.GET.get("page"),
        per_page=10,
    )

    context = {
        "rows": page_obj,
        "page_obj": page_obj,
        "paginator": paginator,
        "totals": summary["totals"],
        "stores": Store.objects.filter(is_active=True).order_by("store"),
        "selected_store": store_id,
        "q": q,
        "start_date": summary["clean_start"],
        "end_date": summary["clean_end"],
    }
    if request.headers.get("HX-Request"):
        return render(request, "partials/daily_inventory_summary_table.html", context)
    return render(request, "pages/daily_inventory_summary.html", context)


@login_required(login_url="login")
def daily_inventory_summary_export_excel(request):
    store_id = resolve_report_store_filter(request, request.GET.get("store"))
    q = (request.GET.get("q") or "").strip()
    start_date = (request.GET.get("start_date") or "").strip()
    end_date = (request.GET.get("end_date") or "").strip()

    summary = get_daily_inventory_summary(
        store_id=store_id,
        product_query=q,
        start_date=start_date,
        end_date=end_date,
    )
    buf = build_daily_inventory_summary_workbook(summary["rows"])
    return _xlsx_response(buf, "daily_inventory_summary")


@login_required(login_url="login")
def daily_sales_summary(request):
    store_id = resolve_report_store_filter(request, request.GET.get("store"))
    q = (request.GET.get("q") or "").strip()
    start_date = (request.GET.get("start_date") or "").strip()
    end_date = (request.GET.get("end_date") or "").strip()

    summary = get_daily_sales_summary(
        store_id=store_id,
        product_query=q,
        start_date=start_date,
        end_date=end_date,
    )

    if request.GET.get("export") == "excel":
        return daily_sales_summary_export_excel(request)

    paginator, page_obj = paginate_queryset(
        summary["rows"],
        request.GET.get("page"),
        per_page=10,
    )

    context = {
        "rows": page_obj,
        "page_obj": page_obj,
        "paginator": paginator,
        "totals": summary["totals"],
        "stores": Store.objects.filter(is_active=True).order_by("store"),
        "selected_store": store_id,
        "q": q,
        "start_date": summary["clean_start"],
        "end_date": summary["clean_end"],
    }
    if request.headers.get("HX-Request"):
        return render(request, "partials/daily_sales_summary_table.html", context)
    return render(request, "pages/daily_sales_summary.html", context)


@login_required(login_url="login")
def daily_sales_summary_export_excel(request):
    store_id = resolve_report_store_filter(request, request.GET.get("store"))
    q = (request.GET.get("q") or "").strip()
    start_date = (request.GET.get("start_date") or "").strip()
    end_date = (request.GET.get("end_date") or "").strip()

    summary = get_daily_sales_summary(
        store_id=store_id,
        product_query=q,
        start_date=start_date,
        end_date=end_date,
    )
    buf = build_daily_sales_summary_workbook(summary["rows"])
    return _xlsx_response(buf, "daily_sales_summary")

@login_required(login_url="login")
def inventory_movement(request):
    store_id = resolve_report_store_filter(request, request.GET.get("store"))
    q = (request.GET.get("q") or "").strip()
    start_date = (request.GET.get("start_date") or "").strip()
    end_date = (request.GET.get("end_date") or "").strip()

    summary = get_inventory_movement_summary(
        store_id=store_id,
        product_query=q,
        start_date=start_date,
        end_date=end_date,
    )

    if request.GET.get("export") == "excel":
        return inventory_movement_export_excel(request)

    paginator, page_obj = paginate_queryset(
        summary["rows"],
        request.GET.get("page"),
        per_page=3,
    )

    context = {
        "rows": page_obj,
        "page_obj": page_obj,
        "paginator": paginator,
        "totals": summary["totals"],
        "stores": Store.objects.filter(is_active=True).order_by("store"),
        "selected_store": store_id,
        "q": q,
        "start_date": summary["clean_start"],
        "end_date": summary["clean_end"],
        "start_date_display": summary["start_date_display"],
        "today_date": summary["today_date"],
    }
    if request.headers.get("HX-Request"):
        return render(request, "partials/inventory_movement_table.html", context)
    return render(request, "pages/inventory_movement.html", context)


@login_required(login_url="login")
def inventory_movement_export_excel(request):
    store_id = resolve_report_store_filter(request, request.GET.get("store"))
    q = (request.GET.get("q") or "").strip()
    start_date = (request.GET.get("start_date") or "").strip()
    end_date = (request.GET.get("end_date") or "").strip()

    summary = get_inventory_movement_summary(
        store_id=store_id,
        product_query=q,
        start_date=start_date,
        end_date=end_date,
    )
    buf = build_inventory_movement_workbook(summary["rows"])
    return _xlsx_response(buf, "inventory_movement")


@login_required(login_url="login")
def transfer_out_create(request):
    success_message = None
    error_message = None

    if request.method == "POST":
        transfer_form = OutTransferOrderForm(request.POST, user=request.user)
        item_form = OutTransferItemForm()

        product_ids = request.POST.getlist("product")
        quantities = request.POST.getlist("transfer_quantity")

        items_data = []
        parse_error = None
        for p_id, qty_raw in zip(product_ids, quantities):
            p_id = (p_id or "").strip()
            qty_raw = (qty_raw or "").strip()
            if not p_id and not qty_raw:
                continue
            if not p_id or not qty_raw:
                parse_error = "Each item row must have both a product and a quantity."
                break
            try:
                product = Product.objects.get(pk=p_id)
                qty_val = int(qty_raw)
            except (Product.DoesNotExist, ValueError):
                parse_error = "Invalid product or whole-number quantity entered in transfer lines."
                break
            items_data.append({"product": product, "transfer_quantity": qty_val})

        if parse_error:
            error_message = parse_error
        elif transfer_form.is_valid():
            try:
                transfer_order = create_out_transfer(
                    pickup_station=transfer_form.cleaned_data["pickup_station"],
                    destination_station=transfer_form.cleaned_data["destination_station"],
                    items_data=items_data,
                    user=request.user,
                )
                success_message = (
                    f"Out-transfer {transfer_order.transfer_id} shipped from "
                    f"{transfer_order.pickup_station.store} to {transfer_order.destination_station.store}."
                )
                transfer_form = OutTransferOrderForm(user=request.user)
                item_form = OutTransferItemForm()
            except (ValidationError, PermissionDenied) as exc:
                error_message = "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
        else:
            error_message = "Please fix the transfer details above."

        context = {
            "transfer_form": transfer_form,
            "item_form": item_form,
            "success_message": success_message,
            "error_message": error_message,
        }
        if request.headers.get("HX-Request"):
            return render(request, "partials/transfer_out_form.html", context)
        return render(request, "pages/transfer_out.html", context)

    transfer_form = OutTransferOrderForm(user=request.user)
    item_form = OutTransferItemForm()
    return render(
        request,
        "pages/transfer_out.html",
        {
            "transfer_form": transfer_form,
            "item_form": item_form,
            "success_message": success_message,
            "error_message": error_message,
        },
    )


@login_required(login_url="login")
def transfer_receive_list(request):
    stores = Store.objects.filter(is_active=True).order_by("store")
    selected_store_id = resolve_report_store_filter(request, request.GET.get("store"))
    start_dt, end_dt, clean_start, clean_end = parse_date_range(
        request.GET.get("start_date"),
        request.GET.get("end_date"),
    )

    transfers = (
        TransferOrder.objects.select_related(
            "pickup_station",
            "destination_station",
            "prepared_by",
            "approved_by",
        )
        .prefetch_related("items__product")
        .order_by("-created_at", "-id")
    )

    if selected_store_id:
        transfers = transfers.filter(destination_station_id=selected_store_id)
    if start_dt:
        transfers = transfers.filter(created_at__gte=start_dt)
    if end_dt:
        transfers = transfers.filter(created_at__lte=end_dt)
    if start_dt and end_dt and start_dt > end_dt:
        transfers = transfers.none()

    return render(
        request,
        "pages/transfer_receive_list.html",
        {
            "transfers": transfers,
            "stores": stores,
            "selected_store_id": selected_store_id,
            "start_date": clean_start,
            "end_date": clean_end,
        },
    )


@login_required(login_url="login")
def transfer_receive_detail(request, transfer_id: int):
    transfer = get_object_or_404(
        TransferOrder.objects.select_related(
            "pickup_station",
            "destination_station",
            "prepared_by",
            "approved_by",
        ).prefetch_related("items__product"),
        pk=transfer_id,
    )
    return render(request, "pages/transfer_receive_detail.html", {"transfer": transfer})


@login_required(login_url="login")
def process_transfer_item(request, item_id: int):
    if request.method != "POST":
        return HttpResponseBadRequest("POST required.")

    raw_qty = (request.POST.get("received_qty") or "").strip()
    discrepancy_note = (request.POST.get("discrepancy_reason") or "").strip()

    try:
        received_qty = int(raw_qty)
    except ValueError:
        return HttpResponse(
            "<span class='text-xs font-medium text-rose-600'>Invalid quantity</span>",
            status=400,
        )

    try:
        line_item = receive_transfer_item(
            line_item_id=item_id,
            received_qty=received_qty,
            discrepancy_note=discrepancy_note,
            user=request.user,
        )
    except (ValidationError, PermissionDenied) as exc:
        msg = "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
        return HttpResponse(
            f"<span class='text-xs font-medium text-rose-600'>{msg}</span>",
            status=400,
        )

    return render(request, "partials/transfer_receive_row_status.html", {"item": line_item})


@login_required(login_url="login")
def live_variance_calc(request, item_id: int):
    line_item = get_object_or_404(TransferLineItem, pk=item_id)
    raw_qty = (request.GET.get("received_qty") or "").strip()
    try:
        received_qty = int(raw_qty)
    except ValueError:
        received_qty = 0

    variance_qty, reason = compute_transfer_variance(line_item.transfer_quantity, received_qty)

    return render(
        request,
        "partials/transfer_live_variance.html",
        {
            "item": line_item,
            "variance_qty": variance_qty,
            "reason": reason,
        },
    )

def _attach_card_meta(products_qs):
    product_ids = list(products_qs.values_list("pk", flat=True))
    stock_map = dict(
        InventoryStore.objects.filter(product_id__in=product_ids)
        .values("product_id")
        .annotate(total_qty=Sum("balance"))
        .values_list("product_id", "total_qty")
    )

    items = []
    for prod in products_qs:
        scd_price = get_active_selling_price(product=prod, current_only=True)
        price = (
            Decimal(str(scd_price))
            if scd_price is not None and Decimal(str(scd_price)) > 0
            else (prod.unit_price or Decimal("0.00"))
        )
        prod.display_price = price
        prod.available_qty = int(stock_map.get(prod.pk) or 0)
        prod.primary_image = prod.images.first()
        items.append(prod)
    return items


def _product_detail_context(product: Product) -> dict:
    scd_price = get_active_selling_price(product=product, current_only=True)
    has_scd_price = scd_price is not None and Decimal(str(scd_price)) > 0
    display_price = (
        Decimal(str(scd_price))
        if has_scd_price
        else (product.unit_price or Decimal("0.00"))
    )

    return {
        "product": product,
        "images": list(product.images.all()),
        "properties": list(product.properties.all()),
        "scd_selling_price": display_price,
        "current_price": product.unit_price or Decimal("0.00"),
        "has_scd_price": has_scd_price,
    }


def home(request):
    # Strictly capped at 3 published & featured products; toggle is_featured in admin/model to control which 3 show
    featured_qs = (
        Product.objects.filter(is_publish=True, is_featured=True)
        .select_related("category")
        .prefetch_related("images")
        .order_by("featured_order", "-id")[:3]
    )
    return render(
        request,
        "storefront/index.html",
        {
            "active_page": "home",
            "featured_products": _attach_card_meta(featured_qs),
        },
    )


def product_list_view(request):
    q = (request.GET.get("q") or "").strip()
    category_id = (request.GET.get("category") or "").strip()

    qs = (
        Product.objects.filter(is_publish=True)
        .select_related("category")
        .prefetch_related("images")
        .order_by("product_id", "product_name")
    )

    if category_id:
        qs = qs.filter(category_id=category_id)

    if q:
        qs = qs.filter(
            Q(product_name__icontains=q)
            | Q(product_id__icontains=q)
            | Q(product_description__icontains=q)
            | Q(category__category__icontains=q)
        )

    categories = ProductCategory.objects.order_by("category")

    paginator = Paginator(qs, 36)
    page_obj = paginator.get_page(request.GET.get("page"))
    products = _attach_card_meta(page_obj.object_list)

    return render(
        request,
        "storefront/product_list.html",
        {
            "active_page": "products",
            "products": products,
            "page_obj": page_obj,
            "paginator": paginator,
            "categories": categories,
            "selected_category": category_id,
            "q": q,
            "total_count": paginator.count,
        },
    )


def product_detail_slug_view(request, slug: str):
    """Standalone product detail page accessed via shareable slug URL."""
    product = get_object_or_404(
        Product.objects.select_related("category").prefetch_related("images", "properties"),
        slug=slug,
        is_publish=True,
    )
    ctx = _product_detail_context(product)
    ctx["active_page"] = "products"
    return render(request, "storefront/product_detail.html", ctx)


def product_detail_drawer_view(request, slug: str):
    """HTMX partial returning the slide-over drawer for a product."""
    product = get_object_or_404(
        Product.objects.select_related("category").prefetch_related("images", "properties"),
        slug=slug,
        is_publish=True,
    )
    return render(request, "storefront/partials/product_detail_drawer.html", _product_detail_context(product))


def services_view(request):
    return render(request, "storefront/services.html", {"active_page": "services"})


def about_view(request):
    return render(request, "storefront/about.html", {"active_page": "about"})

'''
def contact_view(request):
    selected_service = (request.GET.get("service") or "").strip()
    requested_product = (request.GET.get("product") or "").strip()

    service_options = [
        "Sales of Laptops, Printers & Accessories",
        "Repair of Laptops & Printers",
        "Software Installations",
        "Printing of Large-Scale Documents",
        "Photocopy Machine Services",
        "Setting Up Business & School Computer Systems",
        "Student Training in Laptop Repair",
        "System Networking Consultancy",
    ]

    initial_message = ""
    if requested_product:
        if not selected_service:
            selected_service = "Sales of Laptops, Printers & Accessories"
        initial_message = (
            f"Hello Satisfy Info Tech, I would like to purchase / check availability for: {requested_product}."
        )
    elif selected_service:
        initial_message = (
            f"Hello Satisfy Info Tech, I would like more information regarding: {selected_service}."
        )

    return render(
        request,
        "storefront/contact.html",
        {
            "active_page": "contact",
            "service_options": service_options,
            "selected_service": selected_service,
            "initial_message": initial_message,
        },
    )


'''

SERVICE_OPTIONS = [
    "Sales of Laptops, Printers & Accessories",
    "Repair of Laptops & Printers",
    "Software Installations",
    "Printing of Large-Scale Documents",
    "Photocopy Machine Services",
    "Setting Up Business & School Computer Systems",
    "Student Training in Laptop Repair",
    "System Networking Consultancy",
]


def contact_view(request):
    selected_service = (request.GET.get("service") or "").strip()
    requested_product = (request.GET.get("product") or "").strip()

    initial_message = ""
    if requested_product:
        if not selected_service:
            selected_service = "Sales of Laptops, Printers & Accessories"
        initial_message = (
            f"Hello Satisfy Info Tech, I would like to purchase / check availability for: {requested_product}."
        )
    elif selected_service:
        initial_message = (
            f"Hello Satisfy Info Tech, I would like more information regarding: {selected_service}."
        )

    if request.method == "POST":
        form = ServiceInquiryForm(request.POST)
        if form.is_valid():
            inquiry = form.save(commit=False)
            inquiry.is_action = False
            inquiry.save()
            messages.success(
                request,
                "Thank you! Your request has been received by Satisfy Info Tech. Our team will reach out shortly.",
            )
            return redirect("inventory:contact")
        selected_service = (request.POST.get("service_category") or selected_service).strip()
        initial_message = request.POST.get("details") or initial_message
        messages.error(request, "Please correct the errors below and resubmit your request.")
    else:
        form = ServiceInquiryForm(
            initial={
                "service_category": selected_service,
                "details": initial_message,
            }
        )

    return render(
        request,
        "storefront/contact.html",
        {
            "active_page": "contact",
            "form": form,
            "service_options": SERVICE_OPTIONS,
            "selected_service": selected_service,
            "initial_message": initial_message,
        },
    )


@login_required(login_url="login")
def inquiry_list_view(request):
    inquiries = ServiceInquiry.objects.prefetch_related("remarks__author").all()
    return render(
        request,
        "pages/inquiry_list.html",
        {"inquiries": inquiries},
    )


@login_required(login_url="login")
def inquiry_detail_remark_view(request, pk: int):
    inquiry = get_object_or_404(
        ServiceInquiry.objects.prefetch_related("remarks__author"),
        pk=pk,
    )

    if request.method == "POST":
        remark_form = InquiryRemarkForm(request.POST)
        if remark_form.is_valid():
            remark = remark_form.save(commit=False)
            remark.inquiry = inquiry
            remark.author = request.user
            remark.save()
            messages.success(request, "Follow-up remark saved and status updated to Actioned.")
            return redirect("inventory:inquiry_detail", pk=inquiry.pk)
    else:
        remark_form = InquiryRemarkForm()

    return render(
        request,
        "pages/inquiry_detail.html",
        {
            "inquiry": inquiry,
            "remarks": inquiry.remarks.all(),
            "remark_form": remark_form,
        },
    )

def _staff_workspace_context(*, request, success_message=None, form=None, open_modal=False):
    q = (request.POST.get("q") or request.GET.get("q") or "").strip()
    status_filter = (request.POST.get("status") or request.GET.get("status") or "").strip()
    store_id = (request.POST.get("store") or request.GET.get("store") or "").strip()
    page = request.POST.get("page") or request.GET.get("page") or 1

    users_qs = get_filtered_staff(
        user=request.user,
        q=q,
        status=status_filter,
        store_id=store_id,
    )
    paginator, page_obj = paginate_queryset(users_qs, page, per_page=10)

    return {
        "form": form or StaffRegistrationForm(),
        "open_modal": open_modal,
        "success_message": success_message,
        "total_users": users_qs.count(),
        "active_users": users_qs.filter(is_active=True).count(),
        "staff_count": users_qs.filter(is_staff=True).count(),
        "page_obj": page_obj,
        "paginator": paginator,
        "stores": Store.objects.filter(is_active=True).order_by("store"),
        "q": q,
        "status_filter": status_filter,
        "selected_store_id": store_id,
    }


@login_required(login_url="login")
def check_nin(request):
    nin = (request.GET.get("NIN") or "").strip()
    user_id = request.GET.get("user_id") or request.GET.get("candidate_id")
    if not nin:
        return HttpResponse("")
    if len(nin) != 11 or not nin.isdigit():
        return HttpResponse(
            '<span class="text-rose-600 text-xs mt-1 block">NIN must be exactly 11 numeric digits.</span>'
        )
    qs = User.objects.filter(NIN=nin)
    if user_id:
        qs = qs.exclude(pk=user_id)
    if qs.exists():
        return HttpResponse(
            '<span class="text-rose-600 text-xs mt-1 block">This NIN is already registered to another staff member.</span>'
        )
    return HttpResponse(
        '<span class="text-emerald-600 text-xs mt-1 block">NIN is available.</span>'
    )


@login_required(login_url="login")
def check_ph(request):
    ph = (request.GET.get("phone_number") or "").strip()
    user_id = request.GET.get("user_id") or request.GET.get("candidate_id")
    if not ph:
        return HttpResponse("")
    if len(ph) != 11 or not ph.isdigit():
        return HttpResponse(
            '<span class="text-rose-600 text-xs mt-1 block">Phone number must be exactly 11 numeric digits.</span>'
        )
    qs = User.objects.filter(phone_number=ph)
    if user_id:
        qs = qs.exclude(pk=user_id)
    if qs.exists():
        return HttpResponse(
            '<span class="text-rose-600 text-xs mt-1 block">This phone number is already registered to another staff member.</span>'
        )
    return HttpResponse(
        '<span class="text-emerald-600 text-xs mt-1 block">Phone number is available.</span>'
    )


@login_required(login_url="login")
@user_passes_test(has_staff_list_access, login_url="/access-denied/")
def staff_record(request):
    if request.GET.get("export") == "excel":
        return staff_export_excel(request)

    context = _staff_workspace_context(request=request)
    if request.headers.get("HX-Request"):
        return render(request, "partials/staff_record_table.html", context)
    return render(request, "pages/staff_record.html", context)


@login_required(login_url="login")
@user_passes_test(has_staff_list_access, login_url="/access-denied/")
def staff_export_excel(request):
    users_qs = get_filtered_staff(
        user=request.user,
        q=request.GET.get("q", ""),
        status=request.GET.get("status", ""),
        store_id=request.GET.get("store", ""),
    )
    buf = build_staff_workbook(users_qs)
    return _xlsx_response(buf, "staff_records")


@login_required(login_url="login")
@user_passes_test(is_staff_admin, login_url="/access-denied/")
def register_staff_view(request):
    if request.method == "POST":
        form = StaffRegistrationForm(request.POST, request.FILES)
        if form.is_valid():
            staff_user = form.save()
            success_message = (
                f"Staff account for {staff_user.email} created with ID: {staff_user.staff_id}."
            )
            if request.headers.get("HX-Request"):
                context = _staff_workspace_context(
                    request=request,
                    success_message=success_message,
                    form=StaffRegistrationForm(),
                    open_modal=False,
                )
                return render(request, "partials/staff_record_table.html", context)
            return redirect("inventory:staff_record")

        if request.headers.get("HX-Request"):
            return render(
                request,
                "partials/staff_form_inner.html",
                {"form": form, "submit_label": "Register Staff"},
                status=400,
            )
        context = _staff_workspace_context(request=request, form=form, open_modal=True)
        return render(request, "pages/staff_record.html", context)

    form = StaffRegistrationForm()
    if request.headers.get("HX-Request"):
        return render(
            request,
            "partials/staff_form_inner.html",
            {"form": form, "submit_label": "Register Staff"},
        )
    return redirect("inventory:staff_record")


@login_required(login_url="login")
@user_passes_test(is_staff_admin, login_url="/access-denied/")
def update_staff_view(request, pk: int):
    staff_member = get_object_or_404(User, pk=pk)

    if request.method == "POST":
        form = StaffRegistrationForm(request.POST, request.FILES, instance=staff_member)
        if form.is_valid():
            staff_member = form.save()
            success_message = f"Staff profile for {staff_member.email} updated successfully."
            if request.headers.get("HX-Request"):
                context = _staff_workspace_context(
                    request=request,
                    success_message=success_message,
                    form=StaffRegistrationForm(),
                    open_modal=False,
                )
                return render(request, "partials/staff_record_table.html", context)
            return redirect("inventory:staff_record")

        if request.headers.get("HX-Request"):
            return render(
                request,
                "partials/staff_form_inner.html",
                {
                    "form": form,
                    "staff_member": staff_member,
                    "submit_label": "Save Changes",
                },
                status=400,
            )
        context = _staff_workspace_context(request=request, form=form, open_modal=True)
        context["edit_staff_member"] = staff_member
        return render(request, "pages/staff_record.html", context)

    form = StaffRegistrationForm(instance=staff_member)
    if request.headers.get("HX-Request"):
        return render(
            request,
            "partials/staff_form_inner.html",
            {
                "form": form,
                "staff_member": staff_member,
                "submit_label": "Save Changes",
            },
        )
    return redirect("inventory:staff_record")

def healthcheck(request):
    return redirect("inventory:inventory_store_list")