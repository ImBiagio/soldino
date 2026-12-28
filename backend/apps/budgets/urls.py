from django.urls import path

from apps.core.routers import nested

from .views import BudgetViewSet

urlpatterns = [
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
