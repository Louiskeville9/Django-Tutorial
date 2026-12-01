import uuid

from django.db import models

# Create your models here.

class Households(models.Model):
    household_id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    household_name = models.CharField(max_length=100, blank=True, null=True)
    household_type = models.CharField(max_length=100, blank=True, null=True)
    created_by = models.ForeignKey('Profiles', models.DO_NOTHING, db_column='created_by', blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'households'


class PantryItems(models.Model):
    pantry_id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    household = models.ForeignKey(Households, models.DO_NOTHING, blank=True, null=True)
    product = models.ForeignKey('Products', models.DO_NOTHING, blank=True, null=True)
    reciept_item = models.ForeignKey('RecieptItems', models.DO_NOTHING, blank=True, null=True)
    name = models.CharField(max_length=100, blank=True, null=True)
    quantity = models.IntegerField(blank=True, null=True)
    unit = models.CharField(max_length=20, blank=True, null=True)
    purchase_date = models.DateField(blank=True, null=True)
    expiry_date = models.DateTimeField(blank=True, null=True)
    status = models.CharField(max_length=100, blank=True, null=True)
    status_changed_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'pantry_items'


class Products(models.Model):
    product_id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    name = models.CharField(max_length=100, blank=True, null=True)
    category = models.CharField(max_length=100, blank=True, null=True)
    default_shelf_life_days = models.IntegerField(blank=True, null=True)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    default_unit = models.CharField(max_length=20, blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'products'


class Profiles(models.Model):
    user_id = models.UUIDField(primary_key=True)
    display_name = models.CharField(max_length=100, blank=True, null=True)
    created_at = models.DateTimeField(blank=True, null=True)
    household = models.ForeignKey(Households, models.DO_NOTHING, blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'profiles'


class RecieptItems(models.Model):
    reciept_items_id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    reciept = models.ForeignKey('Reciepts', models.DO_NOTHING, blank=True, null=True)
    raw_text = models.CharField(max_length=4000, blank=True, null=True)
    quantity = models.IntegerField(blank=True, null=True)
    total_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    product = models.ForeignKey(Products, models.DO_NOTHING, blank=True, null=True)
    user_confirmed = models.BooleanField(blank=True, null=True)
    discount = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'reciept_items'


class Reciepts(models.Model):
    reciept_id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    household = models.ForeignKey(Households, models.DO_NOTHING, blank=True, null=True)
    uploaded_by = models.ForeignKey(Profiles, models.DO_NOTHING, db_column='uploaded_by', blank=True, null=True)
    image_path = models.CharField(max_length=1000, blank=True, null=True)
    store_name = models.CharField(max_length=100, blank=True, null=True)
    purchase_date = models.DateField(blank=True, null=True)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    ocr_status = models.CharField(max_length=100, blank=True, null=True, default="pending")
    created_at = models.DateTimeField(blank=True, null=True, auto_now_add=True)

    class Meta:
        managed = False
        db_table = 'reciepts'