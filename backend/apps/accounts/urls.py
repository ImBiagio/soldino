from django.urls import path

from apps.core.routers import nested

from .views import AccountTransferViewSet, AccountViewSet, PendingItemViewSet

urlpatterns = [
    *nested("accounts", AccountViewSet, "account"),
    *nested(
        "account-transfers",
        AccountTransferViewSet,
        "accounttransfer",
        list_map={"get": "list", "post": "create"},
        detail_map={"delete": "destroy"},
    ),
    *nested("pending-items", PendingItemViewSet, "pendingitem"),
    path(
        "trackers/<uuid:tracker_pk>/pending-items/<uuid:pk>/convert",
        PendingItemViewSet.as_view({"post": "convert"}),
        name="pendingitem-convert",
    ),
]
