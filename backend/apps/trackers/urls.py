from django.urls import path

from apps.core.routers import nested

from .views import (
    CategoryViewSet,
    InviteAcceptView,
    InvitePreviewView,
    JoinAcceptView,
    JoinPreviewView,
    MembershipViewSet,
    TrackerViewSet,
)

tracker_list = TrackerViewSet.as_view({"get": "list", "post": "create"})
tracker_detail = TrackerViewSet.as_view(
    {"get": "retrieve", "patch": "partial_update", "put": "update", "delete": "destroy"}
)

urlpatterns = [
    path("trackers", tracker_list, name="tracker-list"),
    path("trackers/<uuid:pk>", tracker_detail, name="tracker-detail"),
    path("trackers/<uuid:pk>/archive", TrackerViewSet.as_view({"post": "archive"}),
         name="tracker-archive"),
    path("trackers/<uuid:pk>/unarchive", TrackerViewSet.as_view({"post": "unarchive"}),
         name="tracker-unarchive"),
    path("trackers/<uuid:pk>/duplicate", TrackerViewSet.as_view({"post": "duplicate"}),
         name="tracker-duplicate"),
    path("trackers/<uuid:pk>/invite", TrackerViewSet.as_view({"post": "invite"}),
         name="tracker-invite"),
    path("trackers/<uuid:pk>/join-link",
         TrackerViewSet.as_view({
             "get": "join_link", "post": "join_link", "patch": "join_link", "delete": "join_link",
         }),
         name="tracker-join-link"),
    path("trackers/<uuid:pk>/balances", TrackerViewSet.as_view({"get": "balances"}),
         name="tracker-balances"),
    path("trackers/<uuid:pk>/summary", TrackerViewSet.as_view({"get": "summary"}),
         name="tracker-summary"),
    path("trackers/<uuid:pk>/balance-history",
         TrackerViewSet.as_view({"get": "balance_history"}), name="tracker-balance-history"),
    path("trackers/<uuid:pk>/forecast", TrackerViewSet.as_view({"get": "forecast"}),
         name="tracker-forecast"),
    path("trackers/<uuid:pk>/reconciliation",
         TrackerViewSet.as_view({"get": "reconciliation"}), name="tracker-reconciliation"),
    path("invites/<str:token>", InvitePreviewView.as_view(), name="invite-preview"),
    path("invites/<str:token>/accept", InviteAcceptView.as_view(), name="invite-accept"),
    path("join/<str:code>", JoinPreviewView.as_view(), name="join-preview"),
    path("join/<str:code>/accept", JoinAcceptView.as_view(), name="join-accept"),
    # GET /api/trackers/{id}/members -> lista membri (piano §2.3)
    path("trackers/<uuid:tracker_pk>/members/<uuid:pk>/invite-link",
         MembershipViewSet.as_view({"get": "invite_link"}), name="membership-invite-link"),
    *nested(
        "members",
        MembershipViewSet,
        "membership",
        list_map={"get": "list"},
        detail_map={"patch": "partial_update", "put": "update", "delete": "destroy"},
    ),
    *nested("categories", CategoryViewSet, "category"),
]
