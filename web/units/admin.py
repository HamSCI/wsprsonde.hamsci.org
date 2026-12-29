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
    readonly_fields = ("exact_locator", "grid_check")
    fieldsets = [
        (None, {"fields": ("station_id", "call", "site_label", "region", "country", "grid",
                           "hardware", "gpsdo", "antenna", "mode", "offset_assigned_hz",
                           "date_in_service", "record_status", "ok_to_list_public")}),
        ("Exact position (curator only, never published)", {
            "description": "The unit's own GPS position, as the WS-8 will report it. Public "
                           "pages and the feed show only the grid locator above.",
            "fields": ("exact_lat", "exact_lon", "exact_locator", "grid_check")}),
    ]

    @admin.display(description="Locator from exact position")
    def exact_locator(self, unit):
        return unit.exact_locator or "-"

    @admin.display(description="Agrees with grid locator")
    def grid_check(self, unit):
        agrees = unit.exact_agrees_with_grid
        if agrees is None:
            return "-"
        return "yes" if agrees else f"NO: the exact position is in {unit.exact_locator}"


@admin.register(Channel)
class ChannelAdmin(admin.ModelAdmin):
    list_display = ("unit", "band_mhz", "enabled", "tx_frequency_hz", "nominal_offset_hz",
                    "sources")
    list_filter = ("band_mhz", "enabled")
    search_fields = ("unit__call", "unit__station_id")
