import uuid
from decimal import Decimal
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from rest_framework_simplejwt.views import TokenObtainPairView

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
)
from .permissions import (
    IsAuditorOrAdminForWrite,
    IsAuthenticatedStakeholder,
    IsNationalAdmin,
    IsProposalOwnerOrAuditor,
    IsRegionalAuditorOrAdmin,
)
from .serializers import (
    AgentLoopExecutionSerializer,
    AnomalyAndForecastEventSerializer,
    CostEstimateLineSerializer,
    CostEstimateSerializer,
    FundingAllocationSerializer,
    FundingRoundSerializer,
    GovernorateSerializer,
    HumanApprovalSerializer,
    InspectionEventSerializer,
    MunicipalBudgetSerializer,
    MunicipalitySerializer,
    OnChainZKReceiptSerializer,
    ProjectMilestoneSerializer,
    ProposalClusterSerializer,
    PublicWorkProjectSerializer,
    PublicWorkProposalSerializer,
    QuadraticVoteSerializer,
    SettlementTrancheSerializer,
    SovereignTokenObtainPairSerializer,
    UserProfileSerializer,
    UserRegistrationSerializer,
)
from .services import (
    calculate_quadratic_funding_allocations,
    cast_quadratic_vote,
    ingest_inspection_event,
    process_human_approval,
    recalculate_cost_estimate,
)


def _generate_code(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


# ============================================================================
# 1. Authentication & Profile Views
# ============================================================================
class SovereignTokenObtainPairView(TokenObtainPairView):
    serializer_class = SovereignTokenObtainPairSerializer


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
def register_stakeholder(request):
    serializer = UserRegistrationSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = serializer.save()
    return Response(UserProfileSerializer(user).data, status=status.HTTP_201_CREATED)


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticatedStakeholder])
def current_user_profile(request):
    if request.method == "GET":
        return Response(UserProfileSerializer(request.user).data, status=status.HTTP_200_OK)
    serializer = UserProfileSerializer(request.user, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data, status=status.HTTP_200_OK)


# ============================================================================
# 2. Track 4 Domain ViewSets
# ============================================================================
class GovernorateViewSet(viewsets.ModelViewSet):
    queryset = Governorate.objects.all()
    serializer_class = GovernorateSerializer
    permission_classes = [IsAuditorOrAdminForWrite]


class MunicipalityViewSet(viewsets.ModelViewSet):
    queryset = Municipality.objects.select_related("governorate").all()
    serializer_class = MunicipalitySerializer
    permission_classes = [IsAuditorOrAdminForWrite]

    def get_queryset(self):
        qs = super().get_queryset()
        gov = self.request.query_params.get("governorate")
        if gov:
            qs = qs.filter(governorate__name__iexact=gov)
        return qs


class MunicipalBudgetViewSet(viewsets.ModelViewSet):
    queryset = MunicipalBudget.objects.select_related("municipality").all()
    serializer_class = MunicipalBudgetSerializer
    permission_classes = [IsAuditorOrAdminForWrite]

    def get_queryset(self):
        qs = super().get_queryset()
        muni_id = self.request.query_params.get("municipality_id")
        year = self.request.query_params.get("fiscal_year")
        if muni_id:
            qs = qs.filter(municipality_id=muni_id)
        if year:
            qs = qs.filter(fiscal_year=year)
        return qs


class ProposalClusterViewSet(viewsets.ModelViewSet):
    queryset = ProposalCluster.objects.select_related("municipality").all()
    serializer_class = ProposalClusterSerializer
    permission_classes = [IsAuditorOrAdminForWrite]


class PublicWorkProposalViewSet(viewsets.ModelViewSet):
    queryset = PublicWorkProposal.objects.select_related("municipality", "cluster").all()
    serializer_class = PublicWorkProposalSerializer
    permission_classes = [IsAuthenticatedStakeholder, IsProposalOwnerOrAuditor]

    def get_queryset(self):
        qs = super().get_queryset()
        muni_id = self.request.query_params.get("municipality_id")
        status_param = self.request.query_params.get("status")
        category = self.request.query_params.get("category")
        if muni_id:
            qs = qs.filter(municipality_id=muni_id)
        if status_param:
            qs = qs.filter(status=status_param)
        if category:
            qs = qs.filter(category=category)
        return qs

    def perform_create(self, serializer):
        serializer.save(
            submitted_by=self.request.user,
            proposal_code=_generate_code("PROP"),
        )


class CostEstimateViewSet(viewsets.ModelViewSet):
    queryset = CostEstimate.objects.select_related("proposal").prefetch_related("lines").all()
    serializer_class = CostEstimateSerializer
    permission_classes = [IsAuditorOrAdminForWrite]

    def perform_create(self, serializer):
        estimate = serializer.save(estimate_code=_generate_code("EST"))
        recalculate_cost_estimate(estimate)

    @action(detail=True, methods=["post"], permission_classes=[IsRegionalAuditorOrAdmin])
    def recalculate(self, request, pk=None):
        estimate = recalculate_cost_estimate(self.get_object())
        return Response(self.get_serializer(estimate).data, status=status.HTTP_200_OK)


class CostEstimateLineViewSet(viewsets.ModelViewSet):
    queryset = CostEstimateLine.objects.select_related("cost_estimate").all()
    serializer_class = CostEstimateLineSerializer
    permission_classes = [IsAuditorOrAdminForWrite]

    def perform_create(self, serializer):
        line = serializer.save()
        recalculate_cost_estimate(line.cost_estimate)

    def perform_update(self, serializer):
        line = serializer.save()
        recalculate_cost_estimate(line.cost_estimate)

    def perform_destroy(self, instance):
        estimate = instance.cost_estimate
        instance.delete()
        recalculate_cost_estimate(estimate)


class FundingRoundViewSet(viewsets.ModelViewSet):
    queryset = FundingRound.objects.select_related("municipality", "budget").all()
    serializer_class = FundingRoundSerializer
    permission_classes = [IsAuditorOrAdminForWrite]

    @action(
        detail=True,
        methods=["post"],
        url_path="calculate-allocations",
        permission_classes=[IsRegionalAuditorOrAdmin],
    )
    def calculate_allocations(self, request, pk=None):
        funding_round = self.get_object()
        allocations = calculate_quadratic_funding_allocations(funding_round)
        serializer = FundingAllocationSerializer(allocations, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class QuadraticVoteViewSet(viewsets.ModelViewSet):
    queryset = QuadraticVote.objects.select_related("funding_round", "proposal").all()
    serializer_class = QuadraticVoteSerializer
    permission_classes = [IsAuthenticatedStakeholder]
    http_method_names = ["get", "post", "head", "options"]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        vote = cast_quadratic_vote(
            funding_round=serializer.validated_data["funding_round"],
            proposal=serializer.validated_data["proposal"],
            voter=request.user,
            contribution_tnd=Decimal(str(serializer.validated_data["contribution_tnd"])),
            voter_eligibility_commitment=serializer.validated_data.get(
                "voter_eligibility_commitment", ""
            ),
        )
        return Response(self.get_serializer(vote).data, status=status.HTTP_201_CREATED)


class FundingAllocationViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = FundingAllocation.objects.select_related("funding_round", "proposal").all()
    serializer_class = FundingAllocationSerializer
    permission_classes = [IsAuthenticatedStakeholder]


class PublicWorkProjectViewSet(viewsets.ModelViewSet):
    queryset = PublicWorkProject.objects.select_related("municipality", "proposal").prefetch_related(
        "milestones"
    ).all()
    serializer_class = PublicWorkProjectSerializer
    permission_classes = [IsAuditorOrAdminForWrite]

    def get_queryset(self):
        qs = super().get_queryset()
        muni_id = self.request.query_params.get("municipality_id")
        status_param = self.request.query_params.get("status")
        if muni_id:
            qs = qs.filter(municipality_id=muni_id)
        if status_param:
            qs = qs.filter(status=status_param)
        return qs

    def perform_create(self, serializer):
        serializer.save(project_code=_generate_code("PRJ"))


class ProjectMilestoneViewSet(viewsets.ModelViewSet):
    queryset = ProjectMilestone.objects.select_related("project").all()
    serializer_class = ProjectMilestoneSerializer
    permission_classes = [IsAuditorOrAdminForWrite]


class InspectionEventViewSet(viewsets.ModelViewSet):
    queryset = InspectionEvent.objects.select_related("project", "milestone", "municipality").all()
    serializer_class = InspectionEventSerializer
    permission_classes = [IsAuthenticatedStakeholder]

    def perform_create(self, serializer):
        inspection = serializer.save(inspector=self.request.user)
        ingest_inspection_event(inspection)


class AnomalyAndForecastEventViewSet(viewsets.ModelViewSet):
    queryset = AnomalyAndForecastEvent.objects.select_related("inspection_event", "project").all()
    serializer_class = AnomalyAndForecastEventSerializer
    permission_classes = [IsAuditorOrAdminForWrite]


class AgentLoopExecutionViewSet(viewsets.ModelViewSet):
    queryset = AgentLoopExecution.objects.select_related("proposal", "project").all()
    serializer_class = AgentLoopExecutionSerializer
    permission_classes = [IsAuditorOrAdminForWrite]


class HumanApprovalViewSet(viewsets.ModelViewSet):
    queryset = HumanApproval.objects.select_related("proposal", "project", "settlement_tranche").all()
    serializer_class = HumanApprovalSerializer
    permission_classes = [IsAuthenticatedStakeholder]

    def perform_create(self, serializer):
        serializer.save(
            approval_code=_generate_code("APR"),
            requested_by=self.request.user,
        )

    @action(detail=True, methods=["post"], permission_classes=[IsRegionalAuditorOrAdmin])
    def approve(self, request, pk=None):
        approval = process_human_approval(
            approval=self.get_object(),
            reviewer=request.user,
            decision=HumanApproval.Status.APPROVED,
            reviewer_notes=request.data.get("reviewer_notes", ""),
        )
        return Response(self.get_serializer(approval).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], permission_classes=[IsNationalAdmin])
    def reject(self, request, pk=None):
        approval = process_human_approval(
            approval=self.get_object(),
            reviewer=request.user,
            decision=HumanApproval.Status.REJECTED,
            reviewer_notes=request.data.get("reviewer_notes", ""),
        )
        return Response(self.get_serializer(approval).data, status=status.HTTP_200_OK)


class SettlementTrancheViewSet(viewsets.ModelViewSet):
    queryset = SettlementTranche.objects.select_related("project", "milestone").all()
    serializer_class = SettlementTrancheSerializer
    permission_classes = [IsAuditorOrAdminForWrite]

    def perform_create(self, serializer):
        tranche = serializer.save(tranche_code=_generate_code("TRN"))
        HumanApproval.objects.create(
            approval_code=_generate_code("APR"),
            action_type=HumanApproval.ActionType.TRANCHE_DISBURSEMENT,
            project=tranche.project,
            settlement_tranche=tranche,
            requested_amount_tnd=tranche.amount_tnd,
            reason=f"Mandatory human approval before settling tranche {tranche.tranche_code}.",
            requested_by=self.request.user,
        )


class OnChainZKReceiptViewSet(viewsets.ModelViewSet):
    queryset = OnChainZKReceipt.objects.select_related("settlement_tranche", "project").all()
    serializer_class = OnChainZKReceiptSerializer
    permission_classes = [IsAuditorOrAdminForWrite]


# ============================================================================
# 3. Tunisian Darja Citizen Intent Webhook (Compatible with Starter Template & Student 3)
# ============================================================================
@api_view(["POST"])
@permission_classes([IsAuthenticatedStakeholder])
def darja_intent_webhook(request):
    """
    POST /api/v1/darja-intent/
    Records a Tunisian Darja/French citizen municipal proposal and creates an AgentLoopExecution
    awaiting Student 3's LangGraph agent or invokes the agent runner if available.
    """
    payload = request.data
    municipality_id = payload.get("municipality_id")
    if not municipality_id:
        return Response(
            {"error": True, "detail": {"municipality_id": ["This field is required."]}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    proposal = PublicWorkProposal.objects.create(
        proposal_code=_generate_code("PROP"),
        municipality_id=municipality_id,
        submitted_by=request.user,
        title=payload.get("title", "Proposition citoyenne municipale"),
        description=payload.get(
            "darja_input",
            payload.get("description", "Lazem naslhou el kayyes wel lampadaires kodem el madrsa."),
        ),
        language=payload.get("language", PublicWorkProposal.Language.AR_TN),
        category=payload.get("category", "ROADS"),
        zone_name=payload.get("zone_name", "Centre Ville"),
        latitude=payload.get("latitude", 35.167),
        longitude=payload.get("longitude", 8.836),
        location_is_simulated=payload.get("location_is_simulated", True),
    )

    thread_id = payload.get("thread_id", f"baladiya-{uuid.uuid4().hex[:8]}")
    execution = AgentLoopExecution.objects.create(
        thread_id=thread_id,
        proposal=proposal,
        trigger_source="REST_Darja_Intent",
        darja_transcript=proposal.description,
        status=AgentLoopExecution.Status.AWAITING_HUMAN_APPROVAL,
        current_step="intake",
        approval_required=True,
        explanation="Citizen proposal recorded and queued for LangGraph semantic clustering and cost estimation.",
    )

    return Response(
        {
            "proposal": PublicWorkProposalSerializer(proposal).data,
            "agent_execution": AgentLoopExecutionSerializer(execution).data,
        },
        status=status.HTTP_201_CREATED,
    )