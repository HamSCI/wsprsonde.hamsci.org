from django.contrib import admin

from .models import Channel, Unit


class ChannelInline(admin.TabularInline):
    model = Channel
    extra = 0
    fields = ("band_mhz", "enabled", "tx_frequency_hz", "nominal_offset_hz", "sources")


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    """Django's built-in admin: the comparison point for M6's curator interface."""

    list_display = ("call", "station_id", "site_label", "hardware", "mode", "record_status",
                    "ok_to_list_public")
    list_filter = ("record_status", "hardware", "mode", "ok_to_list_public")
    search_fields = ("call", "station_id", "site_label")
    inlines = [ChannelInline]


@admin.register(Channel)
class ChannelAdmin(admin.ModelAdmin):
    list_display = ("unit", "band_mhz", "enabled", "tx_frequency_hz", "nominal_offset_hz",
                    "sources")
    list_filter = ("band_mhz", "enabled")
    search_fields = ("unit__call", "unit__station_id")
