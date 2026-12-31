from datetime import date, timedelta
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from .models import (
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
    PublicWorkProject,
    PublicWorkProposal,
    QuadraticVote,
    SettlementTranche,
    StakeholderUser,
)
from .services import (
    calculate_quadratic_funding_allocations,
    cast_quadratic_vote,
    recalculate_cost_estimate,
)


class BaladiyaTrustBackendTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        # Geography & Budget fixtures (clearly marked as test data)
        self.gov = Governorate.objects.create(
            code="GOV-KAS-TEST",
            name="Kasserine",
            name_ar="القصرين",
            region="Interior",
            latitude=35.167,
            longitude=8.836,
        )
        self.muni = Municipality.objects.create(
            governorate=self.gov,
            code="MUN-SBEITLA-TEST",
            name="Sbeitla",
            population=75000,
            latitude=35.229,
            longitude=9.129,
            location_is_simulated=True,
        )
        self.budget = MunicipalBudget.objects.create(
            municipality=self.muni,
            fiscal_year=2026,
            total_envelope_tnd=Decimal("500000.000"),
            participatory_pool_tnd=Decimal("100000.000"),
        )

        # 4 Official Stakeholder Roles
        self.citizen1 = StakeholderUser.objects.create_user(
            username="citizen_sbeitla_1",
            email="citizen1@test.tn",
            password="StrongPass2026!",
            role=StakeholderUser.Role.COOP_MEMBER,
            governorate="Kasserine",
            municipality=self.muni,
        )
        self.citizen2 = StakeholderUser.objects.create_user(
            username="citizen_sbeitla_2",
            email="citizen2@test.tn",
            password="StrongPass2026!",
            role=StakeholderUser.Role.COOP_MEMBER,
            governorate="Kasserine",
            municipality=self.muni,
        )
        self.auditor = StakeholderUser.objects.create_user(
            username="auditor_kasserine",
            email="auditor@test.tn",
            password="StrongPass2026!",
            role=StakeholderUser.Role.REGIONAL_AUDITOR,
            governorate="Kasserine",
            municipality=self.muni,
        )
        self.admin = StakeholderUser.objects.create_user(
            username="national_admin",
            email="admin@test.tn",
            password="StrongPass2026!",
            role=StakeholderUser.Role.NATIONAL_ADMIN,
            governorate="Tunis",
        )
        self.agent_user = StakeholderUser.objects.create_user(
            username="baladiya_agent_svc",
            email="agent@test.tn",
            password="StrongPass2026!",
            role=StakeholderUser.Role.AGENT_SERVICE,
            governorate="Kasserine",
        )

    # ------------------------------------------------------------------------
    # 1. Model Constraints & Validation Tests
    # ------------------------------------------------------------------------
    def test_budget_constraint_rejects_pool_exceeding_total(self):
        invalid_budget = MunicipalBudget(
            municipality=self.muni,
            fiscal_year=2027,
            total_envelope_tnd=Decimal("100000.000"),
            participatory_pool_tnd=Decimal("150000.000"),
        )
        with self.assertRaises(Exception):
            invalid_budget.full_clean()

    def test_deterministic_cost_estimation_calculation(self):
        proposal = PublicWorkProposal.objects.create(
            proposal_code="PROP-TEST-001",
            municipality=self.muni,
            submitted_by=self.citizen1,
            title="Eclairage solaire avenue principale",
            description="Installation de 10 lampadaires LED.",
            language=PublicWorkProposal.Language.FR,
            category="LIGHTING",
            zone_name="Cite Ezzouhour",
        )
        estimate = CostEstimate.objects.create(
            proposal=proposal,
            estimate_code="EST-TEST-001",
            labor_cost_tnd=Decimal("2000.000"),
            other_justified_costs_tnd=Decimal("500.000"),
            contingency_pct=Decimal("10.00"),
        )
        CostEstimateLine.objects.create(
            cost_estimate=estimate,
            line_number=1,
            item_description="Lampadaire LED Solaire 120W",
            unit="unit",
            quantity=Decimal("10.000"),
            unit_price_tnd=Decimal("750.000"),
        )
        recalculated = recalculate_cost_estimate(estimate)
        # Materials = 7500, Labor = 2000, Other = 500 -> Base = 10000 + 10% = 11000.000
        self.assertEqual(recalculated.materials_subtotal_tnd, Decimal("7500.000"))
        self.assertEqual(recalculated.total_estimated_tnd, Decimal("11000.000"))

    # ------------------------------------------------------------------------
    # 2. JWT Authentication & Custom Claims Tests
    # ------------------------------------------------------------------------
    def test_jwt_register_login_refresh_and_profile(self):
        reg_resp = self.client.post(
            "/api/auth/register/",
            {
                "username": "new_citizen_tn",
                "email": "new@test.tn",
                "password": "ComplexPassword2026!",
                "governorate": "Kasserine",
                "municipality": self.muni.id,
            },
            format="json",
        )
        self.assertEqual(reg_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(reg_resp.data["role"], StakeholderUser.Role.COOP_MEMBER)
        self.assertTrue(reg_resp.data["residency_commitment_hash"].startswith("0x"))

        login_resp = self.client.post(
            "/api/auth/login/",
            {"username": "auditor_kasserine", "password": "StrongPass2026!"},
            format="json",
        )
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", login_resp.data)
        self.assertIn("refresh", login_resp.data)

        refresh_resp = self.client.post(
            "/api/auth/refresh/",
            {"refresh": login_resp.data["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", refresh_resp.data)

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_resp.data['access']}")
        me_resp = self.client.get("/api/auth/me/")
        self.assertEqual(me_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(me_resp.data["role"], StakeholderUser.Role.REGIONAL_AUDITOR)

    # ------------------------------------------------------------------------
    # 3. RBAC, Object-Level Authorization & PII Protection Tests
    # ------------------------------------------------------------------------
    def test_unauthorized_and_rbac_enforcement(self):
        # Unauthenticated access rejected
        unauth_resp = self.client.get("/api/v1/proposals/")
        self.assertEqual(unauth_resp.status_code, status.HTTP_401_UNAUTHORIZED)

        # Citizen cannot create a municipal budget (403 Forbidden)
        self.client.force_authenticate(user=self.citizen1)
        forbidden_budget = self.client.post(
            "/api/v1/budgets/",
            {
                "municipality": self.muni.id,
                "fiscal_year": 2028,
                "total_envelope_tnd": "200000.000",
                "participatory_pool_tnd": "50000.000",
            },
            format="json",
        )
        self.assertEqual(forbidden_budget.status_code, status.HTTP_403_FORBIDDEN)

        # Citizen1 creates proposal; PII (submitted_by) is excluded from response
        create_prop = self.client.post(
            "/api/v1/proposals/",
            {
                "municipality": self.muni.id,
                "title": "Taslih el kayyes kodem el madrsa",
                "description": "El kayyes mahfour barcha fi nahj el madrsa.",
                "language": "ar-TN",
                "category": "ROADS",
                "zone_name": "Hay El Intilaka",
            },
            format="json",
        )
        self.assertEqual(create_prop.status_code, status.HTTP_201_CREATED)
        self.assertNotIn("submitted_by", create_prop.data)
        prop_id = create_prop.data["id"]

        # Citizen2 cannot edit Citizen1's proposal (object-level permission)
        self.client.force_authenticate(user=self.citizen2)
        edit_other = self.client.patch(
            f"/api/v1/proposals/{prop_id}/",
            {"title": "Hacked Title"},
            format="json",
        )
        self.assertEqual(edit_other.status_code, status.HTTP_403_FORBIDDEN)

    # ------------------------------------------------------------------------
    # 4. Quadratic Funding Math & Validation Tests
    # ------------------------------------------------------------------------
    def test_quadratic_funding_calculation_and_limits(self):
        now = timezone.now()
        f_round = FundingRound.objects.create(
            municipality=self.muni,
            budget=self.budget,
            round_code="RND-2026-Q4",
            title="Budget Participatif Sbeitla 2026",
            matching_pool_tnd=Decimal("1000.000"),
            max_contribution_per_voter_tnd=Decimal("100.000"),
            starts_at=now - timedelta(days=1),
            ends_at=now + timedelta(days=7),
            status=FundingRound.Status.OPEN,
        )
        prop_a = PublicWorkProposal.objects.create(
            proposal_code="PROP-QF-A",
            municipality=self.muni,
            submitted_by=self.citizen1,
            title="Route Ecole",
            description="Route",
            zone_name="Zone A",
        )
        prop_b = PublicWorkProposal.objects.create(
            proposal_code="PROP-QF-B",
            municipality=self.muni,
            submitted_by=self.citizen2,
            title="Parc Public",
            description="Parc",
            zone_name="Zone B",
        )

        # Proposal A gets 2 small votes of 25 TND -> (sqrt(25) + sqrt(25))^2 = (5 + 5)^2 = 100
        cast_quadratic_vote(
            funding_round=f_round,
            proposal=prop_a,
            voter=self.citizen1,
            contribution_tnd=Decimal("25.000"),
        )
        cast_quadratic_vote(
            funding_round=f_round,
            proposal=prop_a,
            voter=self.citizen2,
            contribution_tnd=Decimal("25.000"),
        )
        # Proposal B gets 1 large vote of 100 TND -> (sqrt(100))^2 = 100
        cast_quadratic_vote(
            funding_round=f_round,
            proposal=prop_b,
            voter=self.auditor,
            contribution_tnd=Decimal("100.000"),
        )

        allocations = calculate_quadratic_funding_allocations(f_round)
        self.assertEqual(len(allocations), 2)
        by_code = {a.proposal.proposal_code: a for a in allocations}
        # Equal QF scores (100 vs 100) -> 500.000 TND match each
        self.assertEqual(by_code["PROP-QF-A"].quadratic_match_tnd, Decimal("500.000"))
        self.assertEqual(by_code["PROP-QF-B"].quadratic_match_tnd, Decimal("500.000"))

        # Exceeding max contribution via REST returns 400
        self.client.force_authenticate(user=self.citizen1)
        bad_vote = self.client.post(
            "/api/v1/quadratic-votes/",
            {
                "funding_round": f_round.id,
                "proposal": prop_a.id,
                "contribution_tnd": "500.000",
            },
            format="json",
        )
        self.assertEqual(bad_vote.status_code, status.HTTP_400_BAD_REQUEST)

    # ------------------------------------------------------------------------
    # 5. Inspection Anomaly Trigger, Human Approval & Blockchain Receipt Tests
    # ------------------------------------------------------------------------
    def test_inspection_anomaly_human_approval_and_zk_receipt(self):
        proposal = PublicWorkProposal.objects.create(
            proposal_code="PROP-PRJ-01",
            municipality=self.muni,
            submitted_by=self.citizen1,
            title="Renovation Ecole Primaire",
            description="Renovation toiture et salles",
            zone_name="Centre",
            status=PublicWorkProposal.Status.APPROVED,
        )
        project = PublicWorkProject.objects.create(
            project_code="PROJECT-00012",
            proposal=proposal,
            municipality=self.muni,
            project_manager=self.auditor,
            title="Renovation Ecole Primaire",
            approved_budget_tnd=Decimal("50000.000"),
            start_date=date(2026, 11, 1),
            expected_end_date=date(2027, 2, 1),
        )
        milestone = ProjectMilestone.objects.create(
            project=project,
            sequence_number=1,
            title="Gros oeuvre",
            target_progress_pct=65.0,
            planned_budget_tnd=Decimal("20000.000"),
            due_date=date(2026, 12, 15),
        )

        # Ingest inspection with 23% progress gap -> triggers anomaly & pauses project
        self.client.force_authenticate(user=self.auditor)
        ins_resp = self.client.post(
            "/api/v1/inspections/",
            {
                "event_id": "INS-0001",
                "project_id": project.id,
                "milestone_id": milestone.id,
                "municipality_id": self.muni.id,
                "timestamp": "2026-12-02T10:30:00Z",
                "reported_progress_pct": 42.0,
                "expected_progress_pct": 65.0,
                "disbursed_amount": 18000.0,
                "completed_work_value": 11500.0,
                "latitude": 35.167,
                "longitude": 8.836,
                "location_is_simulated": True,
                "evidence_reference": "inspection/photo-0001.jpg",
            },
            format="json",
        )
        self.assertEqual(ins_resp.status_code, status.HTTP_201_CREATED)
        project.refresh_from_db()
        self.assertEqual(project.status, PublicWorkProject.Status.PAUSED_ANOMALY)
        self.assertTrue(AnomalyAndForecastEvent.objects.filter(inspection_event__event_id="INS-0001").exists())

        # Create settlement tranche -> automatically creates PENDING HumanApproval
        tranche_resp = self.client.post(
            "/api/v1/settlement-tranches/",
            {
                "project": project.id,
                "milestone": milestone.id,
                "tranche_number": 1,
                "amount_tnd": "15000.000",
            },
            format="json",
        )
        self.assertEqual(tranche_resp.status_code, status.HTTP_201_CREATED)
        tranche = SettlementTranche.objects.get(id=tranche_resp.data["id"])
        approval = tranche.human_approval
        self.assertEqual(approval.status, HumanApproval.Status.PENDING)

        # Citizen cannot approve (403); Auditor approves (200)
        self.client.force_authenticate(user=self.citizen1)
        forbidden_approve = self.client.post(f"/api/v1/human-approvals/{approval.id}/approve/")
        self.assertEqual(forbidden_approve.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.auditor)
        ok_approve = self.client.post(
            f"/api/v1/human-approvals/{approval.id}/approve/",
            {"reviewer_notes": "Verified site progress documents."},
            format="json",
        )
        self.assertEqual(ok_approve.status_code, status.HTTP_200_OK)
        tranche.refresh_from_db()
        self.assertEqual(tranche.status, SettlementTranche.Status.APPROVED)

        # Record verified blockchain receipt (Contract 5.4)
        receipt_resp = self.client.post(
            "/api/v1/zk-receipts/",
            {
                "commitment_hash": "0x" + "a" * 64,
                "transaction_hash": "0x" + "b" * 64,
                "chain_id": 31337,
                "contract_address": "0x5FbDB2315678afecb367f032d93F642f64180aa3",
                "block_number": 123,
                "status": "CONFIRMED",
                "project_reference": "PROJECT-00012",
                "settlement_tranche": tranche.id,
                "project": project.id,
            },
            format="json",
        )
        self.assertEqual(receipt_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(OnChainZKReceipt.objects.count(), 1)