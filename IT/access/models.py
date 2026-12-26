import os
from django.db import models
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.validators import RegexValidator
from django.core.exceptions import ValidationError
from django.utils.text import slugify
from cloudinary.models import CloudinaryField
#from app.models import *


# --- File Validation Helpers ---
def validate_file_extension(value):
    ext = os.path.splitext(value.name)[1]
    valid_extensions = [".jpg", ".jpeg", ".png"]
    if not ext.lower() in valid_extensions:
        raise ValidationError("Unsupported file extension. Allowed: .jpg, .jpeg, .png")


def validate_file_size(value):
    filesize = value.size
    if filesize > 2 * 1024 * 1024:  # 2MB limit
        raise ValidationError("Maximum file size allowed is 2MB")


# --- Models ---


class CustomUserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("The Email field must be set")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self.create_user(email, password, **extra_fields)


class User(AbstractUser):
    # Primary Identifiers
    username = None
    email = models.EmailField(unique=True)

    staff_id = models.CharField(
        max_length=50, unique=True, blank=True, null=True, help_text="Auto-generated Staff ID"
    )

    # Identifiers & Contact Information
    NIN = models.CharField(
        "NIN",
        max_length=11,
        unique=True,
        null=True,
        blank=True,
        validators=[
            RegexValidator(
                regex=r"^\d{11}$",
                message="NIN must be exactly 11 digits.",
                code="invalid_nin",
            )
        ],
    )

    phone_validator = RegexValidator(
        regex=r"^\d{11}$",
        message="Phone number must be exactly 11 digits.",
    )
    phone_number = models.CharField(
        "Phone Number",
        max_length=11,
        validators=[phone_validator],
        unique=True,
        blank=True,
        null=True,
    )

    profile_pic = CloudinaryField(
        "Profile Picture",
        blank=True,
        null=True,
        validators=[validate_file_extension, validate_file_size],
    )

    # Personal Information
    GENDER_CHOICES = [
        ("Male", "Male"),
        ("Female", "Female"),
    ]
    gender = models.CharField(
        max_length=10, choices=GENDER_CHOICES, blank=True, null=True
    )
    dob = models.DateField(verbose_name="D.O.B", blank=True, null=True)
    address = models.TextField(blank=True, null=True)

    # Role & Employment
    Grade = [
        ("CEO", "CEO"),
        ("Manager", "Manager"),
        ("Sales Associate", "Sales Associate"),
        ("Inventory Supervisor", "Inventory Supervisor"),
        ("Account Manager", "Account Manager"),
        ("Stock Controller", "Stock Controller"),
    ]
    grade = models.CharField("Grade", max_length=50, choices=Grade, null=True, blank=True)

    hire_date = models.DateField(blank=True, null=True)
    exit_date = models.DateField(blank=True, null=True)

    STATUS_CHOICES = [
        ("Active", "Active"),
        ("Suspended", "Suspended"),
        ("Exited", "Exited"),
    ]
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default="Active"
    )
    is_active = models.BooleanField(default=False)

    store = models.ForeignKey(
            "app.Store",
            on_delete=models.SET_NULL,
            null=True,
            blank=True,
            related_name="staff_users",
        )
    can_switch_stores = models.BooleanField(default=False)
    

    # Staff List Permission
    can_access_staff_list = models.BooleanField("Staff List Access", default=False)
    
    can_access_all_stores = models.BooleanField("All Stores Access", default=False)

    # Group Permissions
    can_access_stock_reports = models.BooleanField("Stock & Reports Access", default=False)
    can_access_inventory_balance = models.BooleanField("Inventory Balance Access", default=False)
    can_access_inventory_movement = models.BooleanField("Inventory Movement Access", default=False)
    can_access_inventory_summary = models.BooleanField("Inventory Summary Access", default=False)
    can_access_inventory_transfer = models.BooleanField("Inventory Transfer Access", default=False)
    can_access_inventory_history  = models.BooleanField("Inventory History Access", default=False)
    
    can_access_sales_invoicing = models.BooleanField("Sales Invoicing Access", default=False)
    can_access_customer_invoice = models.BooleanField("Customer Invoice Access", default=False)
    can_access_invoice_history = models.BooleanField("Invoice History Access", default=False)
    can_access_product_profit = models.BooleanField("Product Profit Access", default=False)
    
    can_access_pricing = models.BooleanField("Pricing Access", default=False)
    can_access_selling_price = models.BooleanField("Selling Price Access", default=False)
    can_access_cost_price = models.BooleanField("Cost Price Access", default=False)
    
    can_access_catalog_setup = models.BooleanField("Catalog Setup Access", default=False)
    can_access_product_setup = models.BooleanField("Product Setup Access", default=False)
    can_access_product_list = models.BooleanField("Product List Access", default=False)
    can_access_store_setup = models.BooleanField("Store Setup Access", default=False)
    can_access_product_category_setup = models.BooleanField("Product Category Setup Access", default=False)
    
    can_access_inquiries = models.BooleanField("Inquiries Access", default=False)
    

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    objects = CustomUserManager()

    def save(self, *args, **kwargs):
        # 1. Capitalize Name Fields
        if self.first_name:
            self.first_name = self.first_name.capitalize()
        if self.last_name:
            self.last_name = self.last_name.capitalize()

  

        # 3. Handle Staff ID (Superusers bypass staff ID generation)
        if self.is_superuser:
            self.staff_id = None
            super().save(*args, **kwargs)
        else:
            # Auto-generate staff_id on first save using PK for standard staff/users
            if not self.staff_id:
                super().save(*args, **kwargs)
                self.staff_id = f"ENE/{self.id:03d}"
                super().save(update_fields=["staff_id"])
            else:
                super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.email} ({self.staff_id or 'No ID'})"