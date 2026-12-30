"""Interface Streamlit de l'assistant de gestion de projet multi-agents."""

import uuid
from datetime import date
from pathlib import Path

import streamlit as st
from langgraph.types import Command

from graph import build_graph


def initialiser_session() -> None:
    """Crée une seule fois le graphe : sa mémoire doit survivre aux reruns."""
    if "graphe" not in st.session_state:
        st.session_state.graphe = build_graph()
        st.session_state.thread_id = None  # aucun projet lancé
        st.session_state.erreur = ""


def config() -> dict:
    """Identifie l'exécution en cours auprès du MemorySaver."""
    return {"configurable": {"thread_id": st.session_state.thread_id}}


def executer(entree: dict | Command | None, message: str) -> None:
    """Lance ou reprend le graphe, puis rafraîchit la page."""
    st.session_state.erreur = ""
    with st.spinner(message):
        try:
            st.session_state.graphe.invoke(entree, config())
        except FileNotFoundError as e:
            st.session_state.erreur = f"Note privée introuvable : {Path(e.filename or '').name}"
        except Exception as e:  # LLM indisponible, clé absente, etc.
            st.session_state.erreur = f"{type(e).__name__} : {e}"
    st.rerun()


def afficher_formulaire() -> None:
    """Saisie du projet et lancement (sans st.form, pour afficher la note dès le clic)."""
    nom = st.text_input("Nom du projet", placeholder="Portail association")
    debut = st.date_input("Date de début", value=date.today(), format="DD/MM/YYYY")
    brief = st.text_area("Brief du projet")
    confidentiel = st.checkbox("Donnée confidentielle (Mistral 7B local uniquement)")
    note = ""
    if confidentiel:
        note = st.text_input("Nom de la note privée", value="exemple_confidentiel.txt")

    if st.button("Lancer les agents", type="primary"):
        if not nom.strip() or not brief.strip():
            st.warning("Renseignez le nom et le brief du projet.")
            return
        st.session_state.thread_id = str(uuid.uuid4())  # nouvelle exécution
        entree = {
            "project_name": nom.strip(),
            "brief": brief.strip(),
            "start_date": debut.isoformat(),
            "is_confidential": confidentiel,
            "note_filename": note.strip(),
        }
        moteur = "Mistral 7B en local (1 à 2 minutes)" if confidentiel else "Gemini (cloud)"
        executer(entree, f"Agents en cours avec {moteur}...")


def afficher_trace(etat: dict) -> None:
    """Affiche le moteur utilisé et chaque étape exécutée."""
    if etat.get("mode_used"):
        st.info(f"Moteur utilisé : **{etat['mode_used']}**")
    st.subheader("Trace d'exécution")
    for i, etape in enumerate(etat.get("trace", []), start=1):
        st.markdown(f"{i}. `{etape}`")


def afficher_validation(etat: dict) -> None:
    """Pause Human-in-the-Loop : plan, tâches et décision."""
    st.subheader("Plan proposé")
    st.markdown(etat["plan"])
    st.subheader("Tâches")
    st.dataframe(etat["tasks"], hide_index=True)

    st.subheader("Validation humaine (Human-in-the-Loop)")
    # La clé change à chaque étape : le champ est vidé après une révision
    commentaire = st.text_area("Commentaire / ajustement demandé", key=f"avis_{len(etat['trace'])}")
    gauche, droite = st.columns(2)
    if gauche.button("✅ Approuver et exporter", type="primary"):
        executer(Command(resume={"approved": True, "feedback": commentaire}), "Export en cours...")
    if droite.button("🔁 Demander une révision"):
        if commentaire.strip():
            executer(Command(resume={"approved": False, "feedback": commentaire}), "Révision en cours...")
        else:
            st.warning("Précisez l'ajustement souhaité dans le commentaire.")


def afficher_resultat(etat: dict) -> None:
    """Résultat final : timeline, aperçu du rapport et téléchargements."""
    st.success("Projet approuvé et exporté.")
    st.subheader("Timeline finale")
    st.dataframe(etat["timeline"], hide_index=True)

    json_path, report_path = Path(etat["json_path"]), Path(etat["report_path"])
    rapport = report_path.read_text(encoding="utf-8")
    with st.expander("Aperçu du rapport Markdown", expanded=True):
        st.markdown(rapport)
    gauche, droite = st.columns(2)
    gauche.download_button("Télécharger le JSON", json_path.read_bytes(), json_path.name, "application/json")
    droite.download_button("Télécharger le rapport", rapport, report_path.name, "text/markdown")


def main() -> None:
    """Affiche la page selon l'avancement du graphe."""
    st.set_page_config(page_title="Assistant de gestion de projet")
    st.title("Assistant de gestion de projet multi-agents")
    initialiser_session()
    afficher_formulaire()

    if st.session_state.erreur:
        st.error(st.session_state.erreur)
    if not st.session_state.thread_id:
        return

    etape = st.session_state.graphe.get_state(config())  # état sauvegardé par MemorySaver
    st.divider()
    afficher_trace(etape.values)
    if etape.values.get("report_path"):
        afficher_resultat(etape.values)
    elif "human_review" in etape.next:
        afficher_validation(etape.values)
    elif etape.next and st.button("Réessayer l'étape en échec"):
        executer(None, "Nouvelle tentative...")  # None = reprendre au dernier point sauvegardé


main()
