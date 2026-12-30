"""Interface Streamlit de l'assistant de gestion de projet multi-agents."""

import uuid
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from langgraph.types import Command

import mcp_server
from graph import build_graph
from mcp_client import list_mcp_tools

ROLES = ["Frontend Dev", "Backend Dev", "Cloud Engineer", "Data/AI Engineer", "QA Tester", "DevOps"]
# Une couleur fixe par rôle, puis deux pour les rôles ajoutés (palettes lisibles par les daltoniens)
COULEURS_CLAIR = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
COULEURS_SOMBRE = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
GRIS = "#8a8a8a"
LIBELLES = {
    "orchestrator": "Orchestrateur : choix du moteur",
    "planner": "Planner (Gemini) : rédaction du plan",
    "task_splitter": "Task splitter (Gemini) : découpage en tâches",
    "confidential_agent": "Agent confidentiel (Mistral 7B local) : plan et tâches, 1 à 2 minutes",
    "human_review": "Validation humaine enregistrée",
    "timeline_export": "Export : planning et fichiers",
}
EXPORTS = [  # (clé de l'état, libellé, type MIME)
    ("json_path", "Tâches JSON", "application/json"),
    ("report_path", "Rapport Markdown", "text/markdown"),
    ("ics_path", "Calendrier .ics", "text/calendar"),
    ("csv_path", "Jira .csv", "text/csv"),
    ("email_path", "Email .txt", "text/plain"),
]


def initialiser_session() -> None:
    """Crée une seule fois le graphe : sa mémoire doit survivre aux reruns."""
    if "graphe" not in st.session_state:
        st.session_state.graphe = build_graph()
        st.session_state.thread_id = None  # aucun projet lancé
        st.session_state.erreur = ""


def config() -> dict:
    """Identifie l'exécution en cours auprès du MemorySaver."""
    return {"configurable": {"thread_id": st.session_state.thread_id}}


def executer(entree: dict | Command | None, etapes: list[str]) -> None:
    """Lance ou reprend le graphe en affichant chaque étape terminée."""
    st.session_state.erreur = ""
    barre = st.progress(0.0)
    with st.status(LIBELLES[etapes[0]], expanded=True) as statut:
        try:
            faites = 0
            for maj in st.session_state.graphe.stream(entree, config(), stream_mode="updates"):
                for noeud in maj:
                    if noeud == "__interrupt__":  # pause pour la validation humaine
                        continue
                    faites += 1
                    barre.progress(min(faites / len(etapes), 1.0))
                    st.write(f"✅ {LIBELLES[noeud]}")
                    if faites < len(etapes):
                        statut.update(label=LIBELLES[etapes[faites]])
        except FileNotFoundError as e:
            st.session_state.erreur = f"Fichier introuvable : {Path(e.filename or '').name}"
        except Exception as e:  # LLM indisponible, clé absente, etc.
            st.session_state.erreur = f"{type(e).__name__} : {e}"
    st.rerun()


def saisir_equipe() -> list[str]:
    """Rôles prédéfinis et rôles ajoutés, sans doublon."""
    choisis = st.multiselect("Équipe de dev", ROLES, default=["Frontend Dev", "Backend Dev", "QA Tester"])
    ajoutes = st.text_input("Ajouter un rôle", placeholder="UX Designer, Scrum Master")
    return list(dict.fromkeys(choisis + [r.strip() for r in ajoutes.split(",") if r.strip()]))


def afficher_formulaire() -> dict | None:
    """Formulaire (sans st.form, pour réagir à la case) : retourne l'entrée du graphe au lancement."""
    st.header("Nouveau projet")
    nom = st.text_input("Nom du projet", placeholder="Portail association").strip()
    debut = st.date_input("Date de début", value=date.today(), format="DD/MM/YYYY")
    fin = st.date_input("Date de fin (deadline)", value=date.today() + timedelta(days=30), format="DD/MM/YYYY")
    equipe = saisir_equipe()
    brief = st.text_area("Description du projet", height=160).strip()
    confidentiel = st.checkbox("Donnée confidentielle (Mistral 7B local uniquement)")
    note = ""
    if confidentiel:
        note = st.text_input("Nom de la note privée", value="exemple_confidentiel.txt").strip()

    if not st.button("Lancer les agents", type="primary", width="stretch"):
        return None
    if not nom or not brief or not equipe:
        st.warning("Renseignez le nom, la description et au moins un rôle.")
        return None
    if fin < debut:
        st.warning("La deadline doit être après la date de début.")
        return None
    return {"project_name": nom, "brief": brief, "team": equipe, "start_date": debut.isoformat(),
            "end_date": fin.isoformat(), "is_confidential": confidentiel, "note_filename": note}


def afficher_validation(etat: dict) -> None:
    """Pause Human-in-the-Loop : approuver ou demander une révision."""
    with st.container(border=True):
        st.subheader("✋ Validation humaine (Human-in-the-Loop)")
        st.write("Relisez le plan et les tâches dans les onglets ci-dessous. Rien n'est exporté sans votre accord.")
        # La clé change à chaque étape : le champ est vidé après une révision
        avis = st.text_area("Commentaire / ajustement demandé", key=f"avis_{len(etat['trace'])}").strip()
        gauche, droite = st.columns(2)
        approuver = gauche.button("✅ Approuver et exporter", type="primary", width="stretch")
        reviser = droite.button("🔁 Demander une révision", width="stretch")
        if approuver:
            executer(Command(resume={"approved": True, "feedback": avis}), ["human_review", "timeline_export"])
        if reviser and not avis:
            st.warning("Précisez l'ajustement souhaité dans le commentaire.")
        elif reviser:
            agent = "confidential_agent" if etat["is_confidential"] else "task_splitter"
            executer(Command(resume={"approved": False, "feedback": avis}), ["human_review", agent])


@st.cache_data(show_spinner="Connexion au serveur MCP...")
def outils_mcp() -> list[dict]:
    """Découvre les outils une seule fois (chaque connexion démarre un serveur)."""
    return list_mcp_tools()


def afficher_outils_mcp() -> None:
    """Liste les outils découverts sur le serveur MCP."""
    try:
        outils = outils_mcp()
    except Exception as e:  # l'interface reste utilisable pour consulter l'historique
        st.warning(f"Serveur MCP indisponible ({type(e).__name__}).")
        return
    with st.expander(f"MCP Server : {len(outils)} outils connectés via stdio", icon="🔌"):
        for outil in outils:
            st.markdown(f"- `{outil['name']}` : {outil['description'].splitlines()[0]}")


def onglet_plan(etat: dict, planning: dict) -> None:
    """Moteur utilisé, alerte deadline, plan et trace des agents."""
    if etat.get("mode_used"):
        local = etat["is_confidential"]
        st.badge(etat["mode_used"], icon="🔒" if local else "☁️", color="green" if local else "blue")
    if planning["alert"]:
        st.error(planning["alert"], icon="⚠️")
    elif planning["timeline"]:
        st.success("Le planning respecte la deadline.", icon="✅")
    gauche, droite = st.columns([2, 1])
    with gauche:
        st.subheader("Plan proposé")
        # Titres du LLM réduits de deux niveaux, pour rester sous celui de la section
        st.markdown(etat.get("plan", "Plan non disponible.").replace("## ", "#### "))
    with droite:
        st.subheader("Trace d'exécution")
        for i, etape in enumerate(etat.get("trace", []), start=1):
            st.markdown(f"{i}. `{etape}`")


def couleurs_roles(equipe: list[str]) -> dict[str, str]:
    """Associe une couleur stable à chaque rôle, selon le thème clair ou sombre."""
    palette = COULEURS_SOMBRE if st.context.theme.type == "dark" else COULEURS_CLAIR
    ajoutes = [r for r in equipe if r not in ROLES]
    couleurs = dict(zip(ROLES + ajoutes, palette))
    return {role: couleurs.get(role, GRIS) for role in equipe + ["À assigner"]}


def diagramme_gantt(timeline: list[dict], equipe: list[str], deadline: str):
    """Gantt Plotly : une barre par tâche, colorée par rôle, et la deadline en pointillés."""
    df = pd.DataFrame(timeline)
    df["Tâche"] = [f"{i}. {t[:45]}" for i, t in enumerate(df["title"], start=1)]
    df["Fin affichée"] = pd.to_datetime(df["end_date"]) + pd.Timedelta(days=1)  # dernier jour inclus
    fig = px.timeline(
        df, x_start="start_date", x_end="Fin affichée", y="Tâche", color="assignee",
        color_discrete_map=couleurs_roles(equipe), custom_data=["title", "assignee", "start_date", "end_date"],
        category_orders={"Tâche": list(df["Tâche"])}, labels={"assignee": "Rôle"},
    )
    fig.update_traces(width=0.5, hovertemplate="<b>%{customdata[0]}</b><br>%{customdata[1]}<br>"
                      "Du %{customdata[2]} au %{customdata[3]}<extra></extra>")
    fin = pd.Timestamp(deadline) + pd.Timedelta(days=1)
    fig.add_vline(x=fin.timestamp() * 1000, line_dash="dash", line_color=GRIS, annotation_text="Deadline")
    fig.update_xaxes(tickformat="%d/%m", title=None)
    fig.update_yaxes(title=None)
    fig.update_layout(height=160 + 42 * len(df), legend={"orientation": "h", "y": -0.2, "title": None})
    return fig


def onglet_taches(etat: dict, planning: dict) -> None:
    """Chiffres clés, Gantt interactif et tableau des tâches."""
    timeline = planning["timeline"]
    if not timeline:
        st.info("Les tâches ne sont pas encore disponibles.")
        return
    charge, fin, retard = st.columns(3)
    charge.metric("Charge totale", f"{sum(t['effort_days'] for t in timeline)} jours")
    fin.metric("Fin prévue", date.fromisoformat(timeline[-1]["end_date"]).strftime("%d/%m/%Y"))
    retard.metric("Retard", f"{planning['late_days']} jour(s)")
    st.plotly_chart(diagramme_gantt(timeline, etat["team"], etat["end_date"]))
    colonnes = {"title": "Tâche", "assignee": "Assigné à", "priority": "Priorité",
                "effort_days": "Effort (jours)", "start_date": "Début", "end_date": "Fin"}
    st.dataframe(pd.DataFrame(timeline)[list(colonnes)].rename(columns=colonnes), hide_index=True)


def onglet_exports(etat: dict) -> None:
    """Téléchargement des 5 fichiers, disponibles après approbation."""
    if not etat.get("report_path"):
        st.info("Les fichiers seront disponibles après votre approbation.")
        return
    if etat["is_confidential"]:
        st.warning("Projet confidentiel : ces fichiers peuvent reprendre des éléments de la note privée.", icon="🔒")
    for colonne, (cle, libelle, mime) in zip(st.columns(len(EXPORTS)), EXPORTS):
        chemin = Path(etat[cle])
        colonne.download_button(libelle, chemin.read_bytes(), chemin.name, mime, icon="⬇️", width="stretch")
    with st.expander("Aperçu de l'email de lancement", expanded=True):
        st.text(Path(etat["email_path"]).read_text(encoding="utf-8"))


def onglet_historique() -> None:
    """Consulte les rapports déjà présents dans outputs/."""
    rapports = sorted(mcp_server.OUTPUTS.glob("*_report.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not rapports:
        st.info("Aucun rapport généré pour le moment.")
        return
    choix = st.selectbox("Rapport à consulter", rapports,
                         format_func=lambda p: p.name.removesuffix("_report.md").replace("_", " "))
    with st.container(border=True):
        st.markdown(choix.read_text(encoding="utf-8"))


def afficher_projet(etat: dict, suivantes: tuple[str, ...]) -> None:
    """Affiche l'action attendue : valider, réessayer, ou rien si le projet est exporté."""
    if etat.get("report_path"):
        st.success("Projet approuvé et exporté : les fichiers sont dans l'onglet Exports.")
    elif "human_review" in suivantes:
        afficher_validation(etat)
    elif suivantes and st.button("Réessayer l'étape en échec"):
        executer(None, list(suivantes))  # None = reprendre au dernier point sauvegardé


def main() -> None:
    """Formulaire à gauche, projet en cours et onglets à droite."""
    st.set_page_config(page_title="Assistant de gestion de projet", page_icon="📋", layout="wide")
    initialiser_session()
    with st.sidebar:
        entree = afficher_formulaire()
    st.title("Assistant de gestion de projet multi-agents")
    if entree:
        st.session_state.thread_id = str(uuid.uuid4())  # nouvelle exécution
        agents = ["confidential_agent"] if entree["is_confidential"] else ["planner", "task_splitter"]
        executer(entree, ["orchestrator"] + agents)
    if st.session_state.erreur:
        st.error(st.session_state.erreur)

    etat, planning = {}, {"timeline": [], "late_days": 0, "alert": ""}
    if st.session_state.thread_id:
        etape = st.session_state.graphe.get_state(config())  # état sauvegardé par MemorySaver
        etat = etape.values
        if etat.get("tasks"):  # aperçu du planning, avant même l'approbation
            planning = mcp_server.compute_timeline(etat["tasks"], etat["start_date"], etat["end_date"])
        afficher_projet(etat, etape.next)

    plan, taches, exports, historique = st.tabs(["Plan & Trace", "Tâches & Gantt", "Exports", "Historique"])
    with plan:
        afficher_outils_mcp()
        if etat:
            onglet_plan(etat, planning)
        else:
            st.info("Remplissez le formulaire à gauche, puis lancez les agents.")
    with taches:
        onglet_taches(etat, planning)
    with exports:
        onglet_exports(etat)
    with historique:
        onglet_historique()


main()
