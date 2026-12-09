from django.contrib import admin

from .models import Unit


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    """Django's built-in admin: the comparison point for M6's curator interface."""

    list_display = ("call", "station_id", "site_label", "hardware", "mode", "record_status",
                    "ok_to_list_public")
    list_filter = ("record_status", "hardware", "mode", "ok_to_list_public")
    search_fields = ("call", "station_id", "site_label")
