from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import (
    AgentLoopExecution,
    AnomalyAndForecastEvent,
    CostEstimate,
    CostEstimateLine,
    FundingAllocation,
    FundingRound,
    Governorate,
    HumanApproval,
    InspectionEvent,
    MunicipalBudget,
    Municipality,
    OnChainZKReceipt,
    ProjectMilestone,
    ProposalCluster,
    PublicWorkProject,
    PublicWorkProposal,
    QuadraticVote,
    SettlementTranche,
    StakeholderUser,
)


@admin.register(StakeholderUser)
class StakeholderUserAdmin(UserAdmin):
    list_display = ("username", "email", "role", "governorate", "is_staff")
    list_filter = ("role", "governorate", "is_staff")
    fieldsets = UserAdmin.fieldsets + (
        (
            "Baladiya-Trust Stakeholder Profile",
            {"fields": ("role", "governorate", "municipality", "wallet_address", "preferred_dialect")},
        ),
    )


admin.site.register(Governorate)
admin.site.register(Municipality)
admin.site.register(MunicipalBudget)
admin.site.register(ProposalCluster)
admin.site.register(PublicWorkProposal)
admin.site.register(CostEstimate)
admin.site.register(CostEstimateLine)
admin.site.register(FundingRound)
admin.site.register(QuadraticVote)
admin.site.register(FundingAllocation)
admin.site.register(PublicWorkProject)
admin.site.register(ProjectMilestone)
admin.site.register(InspectionEvent)
admin.site.register(AnomalyAndForecastEvent)
admin.site.register(AgentLoopExecution)
admin.site.register(HumanApproval)
admin.site.register(SettlementTranche)
admin.site.register(OnChainZKReceipt)