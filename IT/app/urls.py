from django.urls import path
from . import views

urlpatterns = [
    
    path('',views.home, name="home"),
    # Store Inventory Balances
    path("inventory/stores/", views.inventory_store_list, name="inventory_store_list"),
    path("inventory/stores/export/excel/", views.inventory_store_export_excel, name="inventory_store_export_excel"),
    path("inventory/stores/summary/", views.inventory_store_summary, name="inventory_store_summary"),
    
    path("stores/new/", views.store_create, name="store_create"),
    path("categories/new/", views.category_create, name="category_create"),
    path("stores/<int:pk>/toggle-active/", views.store_toggle_active, name="store_toggle_active"),
    path("categories/<int:pk>/toggle-active/", views.category_toggle_active, name="category_toggle_active"),
    path("stores/export/excel/", views.store_export_excel, name="store_export_excel"),
    path("categories/export/excel/", views.category_export_excel, name="category_export_excel"),

    path("products/", views.product_list, name="product_list"),
    path("products/new/", views.product_create_or_edit, name="product_create"),
    path("products/<int:pk>/edit/", views.product_create_or_edit, name="product_edit"),
    path("products/<int:pk>/", views.product_detail, name="product_detail"),
    path("products/<int:pk>/flags/", views.product_toggle_flags, name="product_toggle_flags"),
    
    path("pricing/", views.selling_price_manage, name="selling_price_manage"),
    path("pricing/export/excel/", views.selling_price_export_excel, name="selling_price_export_excel"),
    
    path("cost-prices/", views.cost_price_manage, name="cost_price_manage"),
    path("pricing/cost/export/excel/", views.cost_price_export_excel, name="cost_price_export_excel"),
    
    path("transactions/new/", views.transaction_create, name="transaction_create"),
    path("transactions/export/excel/", views.transaction_export_excel, name="transaction_export_excel"),
    path("transactions/price-lookup/", views.transaction_price_lookup, name="transaction_price_lookup"),
    
    path("invoices/", views.invoice_list, name="invoice_list"),
    path("invoices/export/excel/", views.invoice_export_excel, name="invoice_export_excel",
),
    path("invoices/new/", views.invoice_create, name="invoice_create"),
    path("invoices/<int:pk>/", views.invoice_detail, name="invoice_detail"),
    path("invoices/<int:pk>/delete/", views.invoice_delete, name="invoice_delete"),
    path("invoices/price-lookup/", views.invoice_price_lookup, name="invoice_price_lookup"),
    path("invoices/store-products/", views.invoice_store_products, name="invoice_store_products"),
    path("invoices/product-profit/", views.invoice_product_profit, name="invoice_product_profit"),
    path("invoices/profit-by-product/export/excel/", views.invoice_product_profit_export_excel, name="invoice_product_profit_export_excel"),
    
    path("reports/daily-inventory/", views.daily_inventory_summary, name="daily_inventory_summary"),
    path("reports/daily-sales/", views.daily_sales_summary, name="daily_sales_summary"),
    path("reports/inventory-movement/", views.inventory_movement, name="inventory_movement"),
    path("inventory/movement/export/excel/", views.inventory_movement_export_excel, name="inventory_movement_export_excel"),
    path("reports/daily-inventory/export/excel/", views.daily_inventory_summary_export_excel,name="daily_inventory_summary_export_excel"),
    path("reports/daily-sales/export/excel/", views.daily_sales_summary_export_excel,name="daily_sales_summary_export_excel"),
    
    # Out-Transfer (Sending Store)
    path("transfers/out/", views.transfer_out_create, name="transfer_out_create"),

    # Incoming Transfers (Receiving Store)
    path("transfers/receive/", views.transfer_receive_list, name="transfer_receive_list"),
    path("transfers/receive/<int:transfer_id>/", views.transfer_receive_detail, name="transfer_receive_detail"),

    # Line-Item Receiving & Live Variance (HTMX)
    path("transfers/items/<int:item_id>/receive/", views.process_transfer_item, name="process_transfer_item"),
    path("transfers/items/<int:item_id>/variance/", views.live_variance_calc, name="live_variance_calc"),
    
    path("products_u/", views.product_list_view, name="product_list_u"),
    path("p/<slug:slug>/", views.product_detail_slug_view, name="product_detail_slug"),
    path("p/<slug:slug>/drawer/", views.product_detail_drawer_view, name="product_detail_drawer"),
    path("services/", views.services_view, name="services"),
    path("about/", views.about_view, name="about"),
    path("contact/", views.contact_view, name="contact"),
    path("inquiries/", views.inquiry_list_view, name="inquiry_list"),
    path("inquiries/<int:pk>/", views.inquiry_detail_remark_view, name="inquiry_detail"),
    
    # Reusable Excel Exports (Products & Service Inquiries)
    path("products/export/excel/", views.products_export_excel, name="products_export_excel"),
    path("inquiries/export/excel/", views.inquiries_export_excel, name="inquiries_export_excel"),
    
    path("staff/", views.staff_record, name="staff_record"),
    path("staff/export/excel/", views.staff_export_excel, name="staff_export_excel"),
    path("staff/register/", views.register_staff_view, name="register_staff"),
    path("staff/<int:pk>/edit/", views.update_staff_view, name="update_staff"),
    path("staff/check-nin/", views.check_nin, name="check_nin"),
    path("staff/check-phone/", views.check_ph, name="check_ph"),
    
]