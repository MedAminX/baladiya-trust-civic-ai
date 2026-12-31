"""Baladiya-Trust Track 4 — Student 5 dashboard (GraphQL + Channels)."""
import json
import os
import time
from datetime import datetime
from html import escape
from urllib.parse import urlsplit

import folium
import pandas as pd
import plotly.express as px
import requests
import streamlit as st
import websocket
from streamlit_folium import st_folium

API = os.environ.get("DASHBOARD_API_URL", "http://127.0.0.1:8000").rstrip("/")
WS = os.environ.get("DASHBOARD_WS_URL", API.replace("https://", "wss://", 1).replace("http://", "ws://", 1)).rstrip("/")
ORIGIN = os.environ.get("DASHBOARD_WS_ORIGIN", API)
EVENTS = {"proposal.created", "project.progress.updated", "inspection.received", "anomaly.detected", "agent.status.updated", "settlement.confirmed"}

DIRECTORY = "{ municipalities(limit: 100) { id name code } }"
DETAIL = """
query Dashboard($offset: Int!) {
  municipalities(limit: 1, offset: $offset) {
    id name code
    budgets { fiscalYear totalEnvelopeTnd participatoryPoolTnd allocatedTnd disbursedTnd status }
    proposals { proposalCode title category language status similarityScore
      cluster { clusterCode title category status }
      costEstimates { estimateCode totalEstimatedTnd methodologyReference isActive
        lines { lineNumber itemDescription quantity unitPriceTnd lineTotalTnd }
      }
    }
    fundingRounds { roundCode title matchingPoolTnd status
      allocations { proposalCode uniqueVotersCount directContributionsTnd quadraticMatchTnd totalAllocatedTnd rank isSelected }
    }
    projects { projectCode proposalCode title status approvedBudgetTnd totalDisbursedTnd overallProgressPct
      latitude longitude locationIsSimulated startDate expectedEndDate
      milestones { sequenceNumber title targetProgressPct actualProgressPct plannedBudgetTnd dueDate status }
      inspections { eventId timestamp expectedProgressPct reportedProgressPct disbursedAmount completedWorkValue ingestionProtocol locationIsSimulated }
      anomalies { eventId detectedAt isAnomaly anomalyScore severity modelVersion forecastedDelayDays }
      tranches { trancheCode trancheNumber amountTnd status milestoneNumber settledAt }
      blockchainReceipts { transactionHash commitmentHash chainId contractAddress blockNumber status networkName }
    }
  }
}
"""
OPERATIONS = """
query Operations($offset: Int!) {
  municipalities(limit: 1, offset: $offset) {
    id projects { projectCode
      agentExecutions { threadId triggerSource status currentStep approvalRequired updatedAt }
      approvals { approvalCode actionType requestedAmountTnd status requestedAt reviewedAt }
    }
  }
}
"""

class DashboardError(Exception):
    pass


def graphql(query, variables=None):
    r = requests.post(API + "/graphql/", json={"query": query, "variables": variables or {}},
                      headers={"Authorization": "Bearer " + st.session_state.token},
                      timeout=10, allow_redirects=False)
    if r.status_code != 200:
        raise DashboardError(f"GraphQL HTTP {r.status_code}")
    data = r.json()
    if data.get("errors"):
        msg = data["errors"][0].get("message", "")
        if msg in {"Authentication required", "Invalid authentication token", "Access denied", "Insufficient permissions"}:
            raise DashboardError(msg)
        raise DashboardError("GraphQL query failed; check the backend console and schema.")
    return data["data"]["municipalities"]


def close_socket():
    sock = st.session_state.pop("ws_socket", None)
    if sock is not None:
        try:
            sock.close(timeout=0.2)
        except Exception:
            pass
    st.session_state.pop("ws_group", None)


def logout():
    close_socket()
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    st.rerun()


def receive_events(municipality_id):
    """Bounded nonblocking-style receive; no background threads or global token cache."""
    s = st.session_state
    now = time.monotonic()
    changed = False
    if s.get("ws_group") != municipality_id and s.get("ws_socket") is not None:
        close_socket()
    if s.get("ws_socket") is None and now >= s.get("ws_retry", 0):
        try:
            sock = websocket.create_connection(
                f"{WS}/ws/events/{municipality_id}/", timeout=10,
                header=["Authorization: Bearer " + s.token], origin=ORIGIN,
            )
            sock.settimeout(0.5)
            s.ws_socket = sock
            s.ws_group = municipality_id
            changed = True
        except (OSError, websocket.WebSocketException) as exc:
            print("WebSocket connection error:", type(exc).__name__, flush=True)
            s.ws_retry = time.monotonic() + 10
    sock = s.get("ws_socket")
    if sock is not None:
        try:
            for _ in range(20):
                raw = sock.recv()
                if not raw:
                    raise websocket.WebSocketConnectionClosedException("closed")
                msg = json.loads(raw)
                if str(msg.get("municipality_id")) == municipality_id and msg.get("event") in EVENTS:
                    s.last_event = msg
                    changed = True
        except websocket.WebSocketTimeoutException:
            pass
        except (OSError, websocket.WebSocketException, ValueError) as exc:
            print("WebSocket receive error:", type(exc).__name__, flush=True)
            close_socket()
            s.ws_retry = time.monotonic() + 10
    return changed


def number(value):
    return float(value or 0)


def money(value):
    return f"{number(value):,.3f} DT"


def table(rows, empty="Aucune donnée disponible."):
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    else:
        st.info(empty)


def project_rows(projects, key):
    return [{"projectCode": p["projectCode"], **row} for p in projects for row in p[key]]


def render(m, ops):
    budgets, proposals, projects = m["budgets"], m["proposals"], m["projects"]
    anomalies = project_rows(projects, "anomalies")
    active_anomalies = [a for a in anomalies if a["isAnomaly"]]
    st.subheader(m["name"])
    if m["code"].startswith("DEMO-") or any(p["projectCode"].startswith("DEMO-") for p in projects):
        st.warning("Données de démonstration enregistrées dans Django. Elles ne représentent pas des travaux réels.")
    st.caption("Indicateurs calculés sur les résultats bornés du schéma GraphQL, pas sur un total national exhaustif.")
    a, b, c, d = st.columns(4)
    a.metric("Budget retourné (tous exercices)", money(sum(number(x["totalEnvelopeTnd"]) for x in budgets)))
    b.metric("Propositions retournées", len(proposals))
    c.metric("Projets retournés", len(projects))
    d.metric("Anomalies signalées", len(active_anomalies))
    tabs = st.tabs(["Budgets & financement", "Propositions", "Projets & carte", "Inspections & anomalies", "Agent & blockchain"])
    with tabs[0]:
        table(budgets)
        if budgets:
            df = pd.DataFrame(budgets)
            cols = ["totalEnvelopeTnd", "participatoryPoolTnd", "allocatedTnd", "disbursedTnd"]
            for col in cols:
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df["fiscalYear"] = df["fiscalYear"].astype(str)
            st.plotly_chart(px.bar(df, x="fiscalYear", y=cols, barmode="group", title="Budget par exercice (DT)"), use_container_width=True)
        st.markdown("**Financement quadratique**")
        table([{k:v for k,v in r.items() if k != "allocations"} for r in m["fundingRounds"]])
        table([{"roundCode": r["roundCode"], **a} for r in m["fundingRounds"] for a in r["allocations"]])
    with tabs[1]:
        table([{**{k:v for k,v in p.items() if k not in ("cluster", "costEstimates")}, "cluster": (p["cluster"] or {}).get("title")} for p in proposals])
        for p in proposals:
            if p["costEstimates"]:
                with st.expander(f"Estimations — {p['proposalCode']}"):
                    for est in p["costEstimates"]:
                        st.write({k:v for k,v in est.items() if k != "lines"})
                        table(est["lines"])
    with tabs[2]:
        table([{k:v for k,v in p.items() if not isinstance(v, list)} for p in projects])
        if projects:
            st.plotly_chart(px.bar(pd.DataFrame(projects), x="projectCode", y="overallProgressPct", color="status", range_y=[0, 100], title="Avancement des projets (%)"), use_container_width=True)
        st.markdown("**Jalons**")
        table(project_rows(projects, "milestones"))
        locations = [p for p in projects if p["latitude"] is not None and p["longitude"] is not None and -90 <= p["latitude"] <= 90 and -180 <= p["longitude"] <= 180]
        if locations:
            fmap = folium.Map(location=[locations[0]["latitude"], locations[0]["longitude"]], zoom_start=10)
            for p in locations:
                simulated = p["locationIsSimulated"]
                label = "SIMULÉE" if simulated else "Déclarée par le backend (non vérifiée)"
                folium.Marker([p["latitude"], p["longitude"]],
                              tooltip=escape(p["projectCode"]) + " — " + label,
                              popup=escape(p["title"]) + "<br>" + label,
                              icon=folium.Icon(color="orange" if simulated else "blue")).add_to(fmap)
            st.caption("Orange : coordonnées simulées. Bleu : coordonnées déclarées, non vérifiées indépendamment.")
            st_folium(fmap, height=380, use_container_width=True, returned_objects=[], key="project_map_" + m["id"])
        else:
            st.info("Aucune coordonnée de projet à afficher.")
    with tabs[3]:
        inspections = project_rows(projects, "inspections")
        table(inspections)
        if inspections:
            df = pd.DataFrame(inspections).sort_values("timestamp")
            chart = df.melt(id_vars=["timestamp", "projectCode"], value_vars=["expectedProgressPct", "reportedProgressPct"], var_name="measure", value_name="progress")
            st.plotly_chart(px.line(chart, x="timestamp", y="progress", color="measure", line_dash="projectCode", markers=True, title="Avancement prévu / constaté (%)"), use_container_width=True)
        st.markdown("**Anomalies et prévisions**")
        table(anomalies)
        st.caption("Les versions de modèles et protocoles proviennent du backend ; DEMO et rule-baseline ne prouvent pas une inférence ML réelle.")
    with tabs[4]:
        st.markdown("**Exécutions agent et approbations**")
        if ops is None:
            st.info("Détails opérationnels désactivés ou non autorisés.")
        else:
            table(project_rows(ops, "agentExecutions"))
            table(project_rows(ops, "approvals"))
        st.markdown("**Tranches de paiement**")
        table(project_rows(projects, "tranches"))
        st.markdown("**Reçus blockchain enregistrés**")
        table(project_rows(projects, "blockchainReceipts"), "Aucun reçu blockchain enregistré.")
        st.caption("Statut fourni par Django uniquement. Le dashboard ne vérifie pas les transactions sur la chaîne et ne déclenche aucun paiement.")


st.set_page_config(page_title="Baladiya-Trust | Command Center", layout="wide")
st.title("Baladiya-Trust — Command Center")
st.caption("ISG Tunis · DS2 · Track 4 · Suivi des travaux municipaux")
s = st.session_state
if "token" not in s:
    with st.form("login", clear_on_submit=True):
        username = st.text_input("Nom d'utilisateur Django")
        password = st.text_input("Mot de passe", type="password")
        submitted = st.form_submit_button("Se connecter")
    if submitted:
        try:
            r = requests.post(API + "/api/auth/login/", json={"username": username, "password": password}, timeout=10, allow_redirects=False)
            if r.status_code != 200:
                st.error("Connexion refusée ou serveur indisponible.")
            else:
                token = r.json()["access"]
                profile = requests.get(API + "/api/auth/me/", headers={"Authorization": "Bearer " + token}, timeout=10, allow_redirects=False)
                if profile.status_code != 200:
                    raise DashboardError("Profile unavailable")
                s.role = profile.json()["role"]
                s.token = token
                st.rerun()
        except (requests.RequestException, ValueError, KeyError, DashboardError):
            st.error("Impossible de se connecter au backend Django.")
    st.stop()

st.sidebar.write("Rôle : " + s.role)
if st.sidebar.button("Se déconnecter"):
    logout()
if st.sidebar.button("Recharger les municipalités"):
    s.pop("directory", None)
    s.pop("snapshot", None)
try:
    if "directory" not in s:
        s.directory = graphql(DIRECTORY)
except (DashboardError, requests.RequestException, ValueError, KeyError):
    st.error("Accès GraphQL indisponible. Vérifie Django ou reconnecte-toi.")
    st.stop()
if not s.directory:
    st.info("Aucune municipalité autorisée pour ce compte.")
    st.stop()
options = {m["id"]: m["name"] for m in s.directory}
mid = st.sidebar.selectbox("Municipalité", list(options), format_func=options.get)
offset = next(i for i, m in enumerate(s.directory) if m["id"] == mid)
st.sidebar.caption("Première page : 100 municipalités au maximum.")
show_ops = st.sidebar.checkbox("Détails opérationnels (si autorisé)", value=s.role in {"NATIONAL_ADMIN", "REGIONAL_AUDITOR", "AGENT_SERVICE"})
if s.get("selection") != (mid, show_ops):
    close_socket()
    s.selection = (mid, show_ops)
    s.pop("snapshot", None)
    s.pop("last_event", None)
    s.ws_retry = 0


@st.fragment(run_every="2s")
def live_dashboard():
    changed = receive_events(mid)
    manual = st.button("Actualiser maintenant")
    now = time.monotonic()
    if changed or manual or "snapshot" not in s or now - s.get("last_fetch", 0) >= 30:
        try:
            records = graphql(DETAIL, {"offset": offset})
            if not records or records[0]["id"] != mid:
                raise DashboardError("Municipality scope changed")
            ops = None
            if show_ops:
                try:
                    records_ops = graphql(OPERATIONS, {"offset": offset})
                    if records_ops and records_ops[0]["id"] == mid:
                        ops = records_ops[0]["projects"]
                except DashboardError as exc:
                    if str(exc) != "Insufficient permissions":
                        raise
            s.snapshot = (records[0], ops)
            s.last_fetch = now
            s.last_fetch_label = datetime.now().astimezone().isoformat(timespec="seconds")
        except (DashboardError, requests.RequestException, ValueError, KeyError):
            s.pop("snapshot", None)
            close_socket()
            s.ws_retry = now + 10
            st.error("Lecture GraphQL impossible. Vérifie le serveur, recharge les municipalités ou reconnecte-toi.")
            return
    if s.get("ws_socket") is not None:
        st.success("WebSocket connecté · actualisation sur événement")
    else:
        st.warning("WebSocket indisponible · actualisation de secours toutes les 30 secondes")
    st.caption("Dernière lecture GraphQL : " + s.get("last_fetch_label", "—"))
    if s.get("last_event"):
        ev = s.last_event
        st.info(f"Dernier événement : {ev['event']} — {ev.get('timestamp', '')}")
    if "snapshot" in s:
        render(*s.snapshot)


live_dashboard()
