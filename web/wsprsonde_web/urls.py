from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path

from units import views

urlpatterns = [
    path("", views.network_map, name="network_map"),
    path("station/<str:station_id>", views.station, name="station"),
    path("assignments", views.assignments, name="assignments"),
    path("healthz", views.healthz, name="healthz"),
    # Accounts (R5.3: the application runs its own; no third-party login). No self sign-up:
    # an administrator creates accounts. Roles per unit (R5.1) wait for agreement 2.
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/password/", auth_views.PasswordChangeView.as_view(), name="password_change"),
    path("accounts/password/done/", auth_views.PasswordChangeDoneView.as_view(),
         name="password_change_done"),
    path("admin/", admin.site.urls),
]
