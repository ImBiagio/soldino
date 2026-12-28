from django.urls import path

from apps.core.routers import nested

from .views import BudgetViewSet
from .widget import (
    WidgetBudgetsView,
    WidgetDevicesView,
    WidgetDeviceView,
    WidgetLinkView,
    WidgetSpendsView,
    WidgetSpendView,
)

urlpatterns = [
    path("widget/devices", WidgetDevicesView.as_view(), name="widget-devices"),
    path("widget/devices/<uuid:pk>", WidgetDeviceView.as_view(), name="widget-device"),
    path("widget/link", WidgetLinkView.as_view(), name="widget-link"),
    path("widget/budgets", WidgetBudgetsView.as_view(), name="widget-budgets"),
    path("widget/spends", WidgetSpendsView.as_view(), name="widget-spends"),
    path("widget/spends/<uuid:pk>", WidgetSpendView.as_view(), name="widget-spend"),
    *nested("budgets", BudgetViewSet, "budget"),
    path(
        "trackers/<uuid:tracker_pk>/budgets/<uuid:pk>/spends",
        BudgetViewSet.as_view({"post": "spends"}),
        name="budget-spends",
    ),
    path(
        "trackers/<uuid:tracker_pk>/budgets/<uuid:pk>/spends/<uuid:spend_pk>",
        BudgetViewSet.as_view({"delete": "delete_spend"}),
        name="budget-spend-detail",
    ),
]
