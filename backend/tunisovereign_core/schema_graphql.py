
import strawberry

from decimal import Decimal
from asgiref.sync import sync_to_async
from graphql import GraphQLError
from strawberry.types import Info
from strawberry.dataloader import DataLoader
from django.db.models import F, Window
from django.db.models.functions import RowNumber
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.exceptions import AuthenticationFailed
from django.db.models import Prefetch
from functools import partial
from .models import FundingRound, FundingAllocation
from datetime import date
from .models import PublicWorkProject, ProjectMilestone
from datetime import datetime
from .models import InspectionEvent, AnomalyAndForecastEvent
from .models import AgentLoopExecution, HumanApproval
from .models import SettlementTranche, OnChainZKReceipt
from .models import StakeholderUser
from strawberry.permission import BasePermission

from .models import (
    Municipality,
    MunicipalBudget,
    ProposalCluster,
    PublicWorkProposal,
    CostEstimate,
    CostEstimateLine,
)


@strawberry.type
class BudgetType:
    id: strawberry.ID
    fiscal_year: int
    total_envelope_tnd: Decimal
    participatory_pool_tnd: Decimal
    allocated_tnd: Decimal
    disbursed_tnd: Decimal
    status: str


@sync_to_async
def require_user(request):

    cached_user = getattr(
        request, "_graphql_user", None
    )

    if cached_user is not None:
        return cached_user

    try:
        result = JWTAuthentication().authenticate(request)
    except AuthenticationFailed:
        raise GraphQLError("Invalid authentication token")

    if request.META.get("HTTP_AUTHORIZATION") and result is None:
        raise GraphQLError("Invalid authentication token")

    user = result[0] if result else request.user

    if not user.is_authenticated or not user.is_active:
        raise GraphQLError("Authentication required")

    allowed_roles = StakeholderUser.Role.values

    if not user.is_superuser and user.role not in allowed_roles:
        raise GraphQLError("Access denied")

    request._graphql_user = user

    return user


def scoped_municipalities(user):

    queryset = Municipality.objects.all()

    if user.is_superuser or user.role == "NATIONAL_ADMIN":
        return queryset

    if user.role == "REGIONAL_AUDITOR":
        if not user.governorate:
            return queryset.none()

        return queryset.filter(
            governorate__name__iexact=user.governorate
        )

    if user.role in ("COOP_MEMBER", "AGENT_SERVICE"):
        if not user.municipality_id:
            return queryset.none()

        return queryset.filter(
            id=user.municipality_id
        )

    return queryset.none()


class CanViewOperationalDetails(BasePermission):

    message = "Insufficient permissions"

    async def has_permission(self, source, info, **kwargs):

        user = await require_user(info.context.request)

        return user.is_superuser or user.role in (
            "REGIONAL_AUDITOR",
            "NATIONAL_ADMIN",
            "AGENT_SERVICE",
        )



@sync_to_async
def batch_load_budgets(keys):
    budgets = MunicipalBudget.objects.filter(
        municipality_id__in=keys
    ).annotate(
        row_number=Window(
            expression=RowNumber(),
            partition_by=[F("municipality_id")],
            order_by=[F("fiscal_year").desc(), F("id").asc()],
        )
    ).filter(
        row_number__lte=20
    ).order_by("municipality_id", "-fiscal_year", "id")

    grouped = {key: [] for key in keys}

    for b in budgets:
        grouped[b.municipality_id].append(
            BudgetType(
                id=str(b.id),
                fiscal_year=b.fiscal_year,
                total_envelope_tnd=b.total_envelope_tnd,
                participatory_pool_tnd=b.participatory_pool_tnd,
                allocated_tnd=b.allocated_tnd,
                disbursed_tnd=b.disbursed_tnd,
                status=b.status,
            )
        )

    return [grouped[key] for key in keys]



@strawberry.type
class ClusterType:
    id: strawberry.ID
    cluster_code: str
    title: str
    category: str
    status: str
    similarity_threshold: float


@strawberry.type
class CostEstimateLineType:
    id: strawberry.ID
    line_number: int
    item_description: str
    unit: str
    quantity: Decimal
    unit_price_tnd: Decimal
    line_total_tnd: Decimal
    price_source_ref: str


@strawberry.type
class CostEstimateType:
    id: strawberry.ID
    estimate_code: str
    materials_subtotal_tnd: Decimal
    labor_cost_tnd: Decimal
    other_justified_costs_tnd: Decimal
    contingency_pct: Decimal
    total_estimated_tnd: Decimal
    methodology_reference: str
    is_active: bool
    lines: list[CostEstimateLineType]


@sync_to_async
def batch_load_estimates(keys):

    estimates = CostEstimate.objects.filter(
        proposal_id__in=keys
    ).annotate(
        row_number=Window(
            expression=RowNumber(),
            partition_by=[F("proposal_id")],
            order_by=[F("created_at").desc(), F("id").asc()],
        )
    ).filter(
        row_number__lte=10
    ).prefetch_related(
        Prefetch(
            "lines",
            queryset=CostEstimateLine.objects.order_by(
                "line_number"
            )[:50],
            to_attr="loaded_lines",
        )
    ).order_by("proposal_id", "-created_at", "id")

    grouped = {key: [] for key in keys}

    for e in estimates:

        lines = [
            CostEstimateLineType(
                id=str(line.id),
                line_number=line.line_number,
                item_description=line.item_description,
                unit=line.unit,
                quantity=line.quantity,
                unit_price_tnd=line.unit_price_tnd,
                line_total_tnd=line.line_total_tnd,
                price_source_ref=line.price_source_ref,
            )
            for line in e.loaded_lines
        ]

        grouped[e.proposal_id].append(
            CostEstimateType(
                id=str(e.id),
                estimate_code=e.estimate_code,
                materials_subtotal_tnd=e.materials_subtotal_tnd,
                labor_cost_tnd=e.labor_cost_tnd,
                other_justified_costs_tnd=e.other_justified_costs_tnd,
                contingency_pct=e.contingency_pct,
                total_estimated_tnd=e.total_estimated_tnd,
                methodology_reference=e.methodology_reference,
                is_active=e.is_active,
                lines=lines,
            )
        )

    return [grouped[key] for key in keys]




@strawberry.type
class ProposalType:
    id: strawberry.ID
    proposal_code: str
    title: str
    category: str
    language: str
    status: str
    similarity_score: float | None
    cluster: ClusterType | None

    estimate_loader: strawberry.Private[DataLoader]

    @strawberry.field
    async def cost_estimates(self) -> list[CostEstimateType]:
        return await self.estimate_loader.load(int(self.id))


@strawberry.type
class FundingAllocationType:
    id: strawberry.ID
    proposal_code: str
    unique_voters_count: int
    direct_contributions_tnd: Decimal
    quadratic_match_tnd: Decimal
    total_allocated_tnd: Decimal
    matching_share_pct: float
    rank: int
    is_selected: bool


@strawberry.type
class FundingRoundType:
    id: strawberry.ID
    round_code: str
    title: str
    matching_pool_tnd: Decimal
    status: str
    allocations: list[FundingAllocationType]


@sync_to_async
def batch_load_funding_rounds(keys):

    rounds = FundingRound.objects.filter(
        municipality_id__in=keys
    ).annotate(
        row_number=Window(
            expression=RowNumber(),
            partition_by=[F("municipality_id")],
            order_by=[F("starts_at").desc(), F("id").asc()],
        )
    ).filter(
        row_number__lte=10
    ).prefetch_related(
        Prefetch(
            "allocations",
            queryset=FundingAllocation.objects
            .select_related("proposal")
            .order_by("rank", "id")[:50],
            to_attr="loaded_allocations",
        )
    ).order_by("municipality_id", "-starts_at", "id")

    grouped = {key: [] for key in keys}

    for r in rounds:

        allocations = [
            FundingAllocationType(
                id=str(a.id),
                proposal_code=a.proposal.proposal_code,
                unique_voters_count=a.unique_voters_count,
                direct_contributions_tnd=a.direct_contributions_tnd,
                quadratic_match_tnd=a.quadratic_match_tnd,
                total_allocated_tnd=a.total_allocated_tnd,
                matching_share_pct=a.matching_share_pct,
                rank=a.rank,
                is_selected=a.is_selected,
            )
            for a in r.loaded_allocations
            if a.proposal.municipality_id == r.municipality_id
        ]

        grouped[r.municipality_id].append(
            FundingRoundType(
                id=str(r.id),
                round_code=r.round_code,
                title=r.title,
                matching_pool_tnd=r.matching_pool_tnd,
                status=r.status,
                allocations=allocations,
            )
        )

    return [grouped[key] for key in keys]




@strawberry.type
class MilestoneType:
    id: strawberry.ID
    sequence_number: int
    title: str
    target_progress_pct: float
    actual_progress_pct: float
    planned_budget_tnd: Decimal
    due_date: date
    status: str



@strawberry.type
class InspectionType:
    event_id: str
    timestamp: datetime
    expected_progress_pct: float
    reported_progress_pct: float
    disbursed_amount: Decimal
    completed_work_value: Decimal
    latitude: float
    longitude: float
    location_is_simulated: bool
    ingestion_protocol: str


@strawberry.type
class AnomalyType:
    id: strawberry.ID
    event_id: str | None
    detected_at: datetime
    is_anomaly: bool
    anomaly_score: float
    severity: str
    model_version: str
    forecasted_delay_days: float



@strawberry.type
class AgentExecutionType:
    thread_id: str
    trigger_source: str
    status: str
    current_step: str
    approval_required: bool
    created_at: datetime
    updated_at: datetime


@strawberry.type
class HumanApprovalType:
    approval_code: str
    action_type: str
    requested_amount_tnd: Decimal
    status: str
    requested_at: datetime
    reviewed_at: datetime | None



@strawberry.type
class SettlementTrancheType:
    tranche_code: str
    tranche_number: int
    amount_tnd: Decimal
    status: str
    milestone_number: int | None
    created_at: datetime
    settled_at: datetime | None


@strawberry.type
class BlockchainReceiptType:
    commitment_hash: str
    transaction_hash: str
    chain_id: int
    contract_address: str
    block_number: int
    status: str
    project_reference: str
    network_name: str
    created_at: datetime





@strawberry.type
class ProjectType:
    id: strawberry.ID
    project_code: str
    proposal_code: str
    title: str
    approved_budget_tnd: Decimal
    total_disbursed_tnd: Decimal
    overall_progress_pct: float
    start_date: date
    expected_end_date: date
    latitude: float
    longitude: float
    location_is_simulated: bool
    status: str

    milestones: list[MilestoneType]
    inspections: list[InspectionType]
    anomalies: list[AnomalyType]
    agent_executions: list[AgentExecutionType] = strawberry.field(
        permission_classes=[CanViewOperationalDetails]
    )

    approvals: list[HumanApprovalType] = strawberry.field(
        permission_classes=[CanViewOperationalDetails]
    )
    tranches: list[SettlementTrancheType]
    blockchain_receipts: list[BlockchainReceiptType]









@sync_to_async
def batch_load_projects(keys):

    projects = PublicWorkProject.objects.filter(
        municipality_id__in=keys,
        proposal__municipality_id=F("municipality_id"),
    ).select_related("proposal").annotate(
        row_number=Window(
            expression=RowNumber(),
            partition_by=[F("municipality_id")],
            order_by=[F("created_at").desc(), F("id").asc()],
        )
    ).filter(
        row_number__lte=50
    ).prefetch_related(
        Prefetch(
            "milestones",
            queryset=ProjectMilestone.objects.order_by(
                "sequence_number"
            )[:50],
            to_attr="loaded_milestones",
        ),
        Prefetch(
            "inspections",
            queryset=InspectionEvent.objects.filter(
                municipality_id=F("project__municipality_id")
            ).order_by("-timestamp", "id")[:50],
            to_attr="loaded_inspections",
        ),
        Prefetch(
            "anomalies",
            queryset=AnomalyAndForecastEvent.objects
            .select_related("inspection_event")
            .order_by("-detected_at", "id")[:50],
            to_attr="loaded_anomalies",
        ),
        Prefetch(
            "agent_executions",
            queryset=AgentLoopExecution.objects.order_by(
                "-created_at", "id"
            )[:20],
            to_attr="loaded_agents",
        ),
         Prefetch(
            "approvals",
            queryset=HumanApproval.objects
            .select_related("agent_execution")
            .order_by("-requested_at", "id")[:20],
            to_attr="loaded_approvals",
        ),

        Prefetch(
            "tranches",
            queryset=SettlementTranche.objects
            .select_related("milestone")
            .order_by("tranche_number", "id")[:50],
            to_attr="loaded_tranches",
        ),
        Prefetch(
            "zk_receipts",
            queryset=OnChainZKReceipt.objects
            .select_related(
                "settlement_tranche",
                "agent_execution",
            )
            .order_by("-block_number", "id")[:50],
            to_attr="loaded_receipts",
        ),

    ).order_by("municipality_id", "-created_at", "id")

    grouped = {key: [] for key in keys}

    for p in projects:

        milestones = [
            MilestoneType(
                id=str(m.id),
                sequence_number=m.sequence_number,
                title=m.title,
                target_progress_pct=m.target_progress_pct,
                actual_progress_pct=m.actual_progress_pct,
                planned_budget_tnd=m.planned_budget_tnd,
                due_date=m.due_date,
                status=m.status,
            )
            for m in p.loaded_milestones
        ]

        inspections = [
            InspectionType(
                event_id=i.event_id,
                timestamp=i.timestamp,
                expected_progress_pct=i.expected_progress_pct,
                reported_progress_pct=i.reported_progress_pct,
                disbursed_amount=i.disbursed_amount,
                completed_work_value=i.completed_work_value,
                latitude=i.latitude,
                longitude=i.longitude,
                location_is_simulated=i.location_is_simulated,
                ingestion_protocol=i.ingestion_protocol,
            )
            for i in p.loaded_inspections
        ]

        anomalies = [
            AnomalyType(
                id=str(a.id),
                event_id=(
                    a.inspection_event.event_id
                    if a.inspection_event else None
                ),
                detected_at=a.detected_at,
                is_anomaly=a.is_anomaly,
                anomaly_score=a.anomaly_score,
                severity=a.severity,
                model_version=a.model_version,
                forecasted_delay_days=a.forecasted_delay_days,
            )
            for a in p.loaded_anomalies
            if a.inspection_event is None
            or (
                a.inspection_event.project_id == p.id
                and a.inspection_event.municipality_id
                == p.municipality_id
            )
        ]

        agents = [
            AgentExecutionType(
                thread_id=a.thread_id,
                trigger_source=a.trigger_source,
                status=a.status,
                current_step=a.current_step,
                approval_required=a.approval_required,
                created_at=a.created_at,
                updated_at=a.updated_at,
            )
            for a in p.loaded_agents
            if a.proposal_id in (None, p.proposal_id)
        ]

        approvals = [
            HumanApprovalType(
                approval_code=a.approval_code,
                action_type=a.action_type,
                requested_amount_tnd=a.requested_amount_tnd,
                status=a.status,
                requested_at=a.requested_at,
                reviewed_at=a.reviewed_at,
            )
            for a in p.loaded_approvals
            if a.proposal_id in (None, p.proposal_id)
            and (
                a.agent_execution is None
                or (
                    a.agent_execution.project_id == p.id
                    and a.agent_execution.proposal_id
                    in (None, p.proposal_id)
                )
            )
        ]

        tranches = [
                    SettlementTrancheType(
                        tranche_code=t.tranche_code,
                        tranche_number=t.tranche_number,
                        amount_tnd=t.amount_tnd,
                        status=t.status,
                        milestone_number=(
                            t.milestone.sequence_number
                            if t.milestone else None
                        ),
                        created_at=t.created_at,
                        settled_at=t.settled_at,
                    )
                    for t in p.loaded_tranches
                    if t.milestone is None
                    or t.milestone.project_id == p.id
                ]
        
        receipts = [
                    BlockchainReceiptType(
                        commitment_hash=r.commitment_hash,
                        transaction_hash=r.transaction_hash,
                        chain_id=r.chain_id,
                        contract_address=r.contract_address,
                        block_number=r.block_number,
                        status=r.status,
                        project_reference=r.project_reference,
                        network_name=r.network_name,
                        created_at=r.created_at,
                    )
                    for r in p.loaded_receipts
                    if (
                        r.settlement_tranche is None
                        or r.settlement_tranche.project_id == p.id
                    )
                    and (
                        r.agent_execution is None
                        or (
                            r.agent_execution.project_id == p.id
                            and r.agent_execution.proposal_id
                            in (None, p.proposal_id)
                        )
                    )
                ]

        grouped[p.municipality_id].append(
            ProjectType(

                id=str(p.id),
                project_code=p.project_code,
                proposal_code=p.proposal.proposal_code,
                title=p.title,
                approved_budget_tnd=p.approved_budget_tnd,
                total_disbursed_tnd=p.total_disbursed_tnd,
                overall_progress_pct=p.overall_progress_pct,
                start_date=p.start_date,
                expected_end_date=p.expected_end_date,
                latitude=p.latitude,
                longitude=p.longitude,
                location_is_simulated=p.location_is_simulated,
                status=p.status,
                milestones=milestones,
                inspections=inspections,
                anomalies=anomalies,
                agent_executions=agents,
                approvals=approvals,
                tranches=tranches,
                blockchain_receipts=receipts,
            )
        )
        

    return [grouped[key] for key in keys]







@strawberry.type
class MunicipalityType:
    id: strawberry.ID
    code: str
    name: str
    population: int
    latitude: float
    longitude: float
    location_is_simulated: bool

    budget_loader: strawberry.Private[DataLoader]
    proposal_loader: strawberry.Private[DataLoader]
    funding_loader: strawberry.Private[DataLoader]
    project_loader: strawberry.Private[DataLoader]

    @strawberry.field
    async def budgets(self) -> list[BudgetType]:
        return await self.budget_loader.load(int(self.id))

    @strawberry.field
    async def proposals(self) -> list[ProposalType]:
        return await self.proposal_loader.load(int(self.id))

    @strawberry.field
    async def funding_rounds(self) -> list[FundingRoundType]:
        return await self.funding_loader.load(int(self.id))

    @strawberry.field
    async def projects(self) -> list[ProjectType]:
        return await self.project_loader.load(int(self.id))





@sync_to_async
def batch_load_proposals(keys, estimate_loader):

    proposals = PublicWorkProposal.objects.filter(
        municipality_id__in=keys
    ).select_related("cluster").annotate(
        row_number=Window(
            expression=RowNumber(),
            partition_by=[F("municipality_id")],
            order_by=[F("created_at").desc(), F("id").asc()],
        )
    ).filter(
        row_number__lte=50
    ).order_by("municipality_id", "-created_at", "id")

    grouped = {key: [] for key in keys}

    for p in proposals:

        cluster = None

        if p.cluster and p.cluster.municipality_id == p.municipality_id:
            cluster = ClusterType(
                id=str(p.cluster.id),
                cluster_code=p.cluster.cluster_code,
                title=p.cluster.title,
                category=p.cluster.category,
                status=p.cluster.status,
                similarity_threshold=p.cluster.similarity_threshold,
            )

        grouped[p.municipality_id].append(
            ProposalType(
                id=str(p.id),
                proposal_code=p.proposal_code,
                title=p.title,
                category=p.category,
                language=p.language,
                status=p.status,
                similarity_score=p.similarity_score,
                cluster=cluster,
                estimate_loader=estimate_loader,
            )
        )

    return [grouped[key] for key in keys]




def get_loaders(request):

    if not hasattr(request, "_graphql_loaders"):

        estimate_loader = DataLoader(
            load_fn=batch_load_estimates
        )

        request._graphql_loaders = {
            "budgets": DataLoader(
                load_fn=batch_load_budgets
            ),
            "estimates": estimate_loader,
            "proposals": DataLoader(
                load_fn=partial(
                    batch_load_proposals,
                    estimate_loader=estimate_loader,
                )
            ),
            "funding": DataLoader(
                load_fn=batch_load_funding_rounds
            ),
            "projects": DataLoader(
                load_fn=batch_load_projects
            ),
        }

    return request._graphql_loaders




@strawberry.type
class Query:

    @strawberry.field
    async def municipalities(
        self,
        info: Info,
        limit: int = 50,
        offset: int = 0,
    ) -> list[MunicipalityType]:

        request = info.context.request
        user = await require_user(request)

        if not 1 <= limit <= 100:
            raise GraphQLError(
                "Limit must be between 1 and 100"
            )

        if offset < 0:
            raise GraphQLError(
                "Offset cannot be negative"
            )

        queryset = scoped_municipalities(
            user
        ).order_by("id")

        municipalities = await sync_to_async(list)(
            queryset[offset:offset + limit]
        )

        loaders = get_loaders(request)

        return [
            MunicipalityType(
                id=str(m.id),
                code=m.code,
                name=m.name,
                population=m.population,
                latitude=m.latitude,
                longitude=m.longitude,
                location_is_simulated=m.location_is_simulated,
                budget_loader=loaders["budgets"],
                proposal_loader=loaders["proposals"],
                funding_loader=loaders["funding"],
                project_loader=loaders["projects"],
            )
            for m in municipalities
        ]


schema = strawberry.Schema(query=Query)




