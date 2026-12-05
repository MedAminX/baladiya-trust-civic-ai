from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from .api_rest import (
    AgentLoopExecutionViewSet,
    AnomalyAndForecastEventViewSet,
    CostEstimateLineViewSet,
    CostEstimateViewSet,
    FundingAllocationViewSet,
    FundingRoundViewSet,
    GovernorateViewSet,
    HumanApprovalViewSet,
    InspectionEventViewSet,
    MunicipalBudgetViewSet,
    MunicipalityViewSet,
    OnChainZKReceiptViewSet,
    ProjectMilestoneViewSet,
    ProposalClusterViewSet,
    PublicWorkProjectViewSet,
    PublicWorkProposalViewSet,
    QuadraticVoteViewSet,
    SettlementTrancheViewSet,
    SovereignTokenObtainPairView,
    current_user_profile,
    darja_intent_webhook,
    register_stakeholder,
)

router = DefaultRouter()
router.register(r"governorates", GovernorateViewSet, basename="governorate")
router.register(r"municipalities", MunicipalityViewSet, basename="municipality")
router.register(r"budgets", MunicipalBudgetViewSet, basename="budget")
router.register(r"proposal-clusters", ProposalClusterViewSet, basename="proposal-cluster")
router.register(r"proposals", PublicWorkProposalViewSet, basename="proposal")
router.register(r"cost-estimates", CostEstimateViewSet, basename="cost-estimate")
router.register(r"cost-estimate-lines", CostEstimateLineViewSet, basename="cost-estimate-line")
router.register(r"funding-rounds", FundingRoundViewSet, basename="funding-round")
router.register(r"quadratic-votes", QuadraticVoteViewSet, basename="quadratic-vote")
router.register(r"funding-allocations", FundingAllocationViewSet, basename="funding-allocation")
router.register(r"projects", PublicWorkProjectViewSet, basename="project")
router.register(r"milestones", ProjectMilestoneViewSet, basename="milestone")
router.register(r"inspections", InspectionEventViewSet, basename="inspection")
router.register(r"anomalies", AnomalyAndForecastEventViewSet, basename="anomaly")
router.register(r"agent-executions", AgentLoopExecutionViewSet, basename="agent-execution")
router.register(r"human-approvals", HumanApprovalViewSet, basename="human-approval")
router.register(r"settlement-tranches", SettlementTrancheViewSet, basename="settlement-tranche")
router.register(r"zk-receipts", OnChainZKReceiptViewSet, basename="zk-receipt")

urlpatterns = [
    # JWT Authentication & Profile
    path("auth/register/", register_stakeholder, name="auth-register"),
    path("auth/login/", SovereignTokenObtainPairView.as_view(), name="auth-login"),
    path("auth/refresh/", TokenRefreshView.as_view(), name="auth-refresh"),
    path("auth/me/", current_user_profile, name="auth-me"),
    # Darja Intent Webhook & Versioned REST API
    path("v1/darja-intent/", darja_intent_webhook, name="darja-intent"),
    path("v1/", include(router.urls)),
]