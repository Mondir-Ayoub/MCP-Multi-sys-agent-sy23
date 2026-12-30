"""Graphe LangGraph : agents de gestion de projet avec validation humaine."""

import json
import re
from datetime import date, timedelta
from typing import TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

import mcp_client
from llm_router import get_cloud_llm, get_local_llm

FORMAT_JSON = '[{"title": "...", "effort_days": 2, "priority": "haute|moyenne|basse", "assignee": "..."}]'
SANS_ROLE = "À assigner"
OUTILS_EXPORT = {"compute_timeline", "save_tasks_json", "export_markdown_report",
                 "export_calendar_ics", "export_jira_csv", "export_email_draft"}
TACHES_DEFAUT = [
    {"title": "Cadrage du projet", "effort_days": 2, "priority": "haute", "assignee": SANS_ROLE},
    {"title": "Réalisation", "effort_days": 5, "priority": "haute", "assignee": SANS_ROLE},
    {"title": "Tests et livraison", "effort_days": 2, "priority": "moyenne", "assignee": SANS_ROLE},
]


class ProjectState(TypedDict):
    """État partagé entre tous les nœuds du graphe."""
    project_name: str
    brief: str
    start_date: str
    end_date: str  # deadline
    team: list[str]
    is_confidential: bool
    note_filename: str
    plan: str
    tasks: list[dict]
    timeline: list[dict]
    late_days: int
    human_feedback: str
    approved: bool
    mode_used: str
    trace: list[str]
    json_path: str
    report_path: str
    ics_path: str
    csv_path: str
    email_path: str


def extract_text(content: str | list) -> str:
    """Retourne le texte d'une réponse LLM (str Ollama ou liste de blocs Gemini)."""
    if isinstance(content, str):
        return content
    return "".join(b if isinstance(b, str) else b.get("text", "") for b in content)


def _choisir_role(valeur: object, team: list[str]) -> str:
    """Ramène la réponse du LLM à un rôle de l'équipe, sinon laisse l'humain décider."""
    for role in sorted(team, key=len, reverse=True):  # le nom le plus précis d'abord
        if role.lower() in str(valeur).lower():
            return role
    return SANS_ROLE


def _parse_tasks(text: str, team: list[str]) -> list[dict]:
    """Extrait le tableau JSON de tâches, ou retourne les tâches par défaut."""
    debut = re.search(r"\[\s*\{", text)
    try:
        brutes, _ = json.JSONDecoder().raw_decode(text[debut.start():])
        taches = []
        for t in brutes:
            jours = re.search(r"\d+", str(t.get("effort_days", 1)))
            effort = max(1, int(jours.group())) if jours else 1
            taches.append({
                "title": str(t["title"]), "effort_days": effort, "priority": str(t.get("priority", "moyenne")),
                "assignee": _choisir_role(t.get("assignee"), team),
            })
        return taches
    except (AttributeError, KeyError, ValueError):  # JSON absent ou malformé
        return [dict(t) for t in TACHES_DEFAUT]


def _contraintes(state: ProjectState) -> str:
    """Équipe et délai à rappeler dans chaque prompt."""
    texte = ""
    if state.get("team"):
        texte += f"\nÉquipe : {', '.join(state['team'])}. Chaque assignee est exactement un de ces rôles."
    if state.get("end_date"):
        jours = (date.fromisoformat(state["end_date"]) - date.fromisoformat(state["start_date"])).days + 1
        texte += (f"\nDélai : du {state['start_date']} au {state['end_date']}. Les tâches s'enchaînent une par une : "
                  f"la somme des effort_days ne doit pas dépasser {jours}.")
    return texte


def _retour_humain(state: ProjectState) -> str:
    """Texte à ajouter au prompt si l'humain a demandé une révision."""
    if not state.get("human_feedback"):
        return ""
    precedentes = json.dumps(state.get("tasks", []), ensure_ascii=False)
    return f"\nTâches précédentes : {precedentes}\nRévision demandée : {state['human_feedback']}"


def _trace(state: ProjectState, message: str, tasks: list[dict] | None = None) -> list[str]:
    """Ajoute une ligne à la trace et signale l'usage des tâches par défaut."""
    if tasks == TACHES_DEFAUT:
        message += " : JSON illisible, tâches par défaut"
    return state.get("trace", []) + [message]


def _appel_mcp(trace: list[str], outil: str, **arguments) -> str | dict | list:
    """Appelle un outil du serveur MCP (stdio) et note l'appel dans la trace."""
    trace.append(f'MCP stdio -> call_tool("{outil}")')
    return mcp_client.call_mcp_tool(outil, arguments)


def orchestrator(state: ProjectState) -> dict:
    """Choisit la branche locale ou cloud, sans appel LLM."""
    if not state["is_confidential"]:
        return {"mode_used": "Cloud (Gemini)", "trace": _trace(state, "orchestrator -> routage Cloud")}
    brief, trace = state["brief"], _trace(state, "orchestrator -> routage Local")
    if state.get("note_filename"):
        try:
            note = _appel_mcp(trace, "read_confidential_note", filename=state["note_filename"])
        except RuntimeError as e:  # le serveur ne transmet pas le détail de l'erreur
            raise RuntimeError(f"Note privée introuvable ou illisible : {state['note_filename']}") from e
        brief += f"\n\nNote confidentielle :\n{note}"
    return {"brief": brief, "mode_used": "Local (Mistral 7B)", "trace": trace}


def confidential_agent(state: ProjectState) -> dict:
    """Branche privée : plan et tâches en un seul appel au LLM local."""
    prompt = (
        f"Tu es chef de projet. Réponds en français.\nBrief : {state['brief']}{_contraintes(state)}{_retour_humain(state)}\n\n"
        "Écris d'abord un plan de 3 à 5 puces courtes, puis une ligne ###JSON###, "
        f"puis uniquement un tableau JSON valide de 3 à 5 tâches au format : {FORMAT_JSON}"
    )
    texte = extract_text(get_local_llm().invoke(prompt).content)
    plan = re.split(r"#+\s*JSON|```|\[\s*\{", texte)[0].strip()
    tasks = _parse_tasks(texte, state.get("team", []))
    return {"plan": plan or "Plan non fourni par le modèle.", "tasks": tasks,
            "trace": _trace(state, "confidential_agent (Mistral local)", tasks)}


def planner(state: ProjectState) -> dict:
    """Branche publique : génère le plan avec Gemini."""
    prompt = (
        "Tu es chef de projet. Rédige en français un plan concis en Markdown "
        "(sections : Objectifs, Phases, Risques), sans introduction.\n"
        f"Brief : {state['brief']}{_contraintes(state)}{_retour_humain(state)}"
    )
    plan = extract_text(get_cloud_llm().invoke(prompt).content).strip()
    return {"plan": plan, "trace": _trace(state, "planner (Gemini)")}


def task_splitter(state: ProjectState) -> dict:
    """Branche publique : découpe le plan en tâches avec Gemini."""
    prompt = (
        "Découpe ce plan en 5 à 7 tâches, dans l'ordre d'exécution. effort_days est un entier. "
        f"Réponds uniquement avec un tableau JSON au format : {FORMAT_JSON}\n"
        f"Plan :\n{state['plan']}{_contraintes(state)}{_retour_humain(state)}"
    )
    tasks = _parse_tasks(extract_text(get_cloud_llm().invoke(prompt).content), state.get("team", []))
    return {"tasks": tasks, "trace": _trace(state, "task_splitter (Gemini)", tasks)}


def human_review(state: ProjectState) -> dict:
    """Met le graphe en pause jusqu'à la décision humaine."""
    decision = interrupt({"plan": state["plan"], "tasks": state["tasks"]})
    approuve = decision["approved"]
    return {"approved": approuve, "human_feedback": decision.get("feedback", ""),
            "trace": _trace(state, f"human_review -> {'approuvé' if approuve else 'révision'}")}


def timeline_export(state: ProjectState) -> dict:
    """Découvre les outils MCP, calcule le planning, puis génère les 5 fichiers."""
    nom, deadline = state["project_name"], state.get("end_date", "")
    decouverts = [outil["name"] for outil in mcp_client.list_mcp_tools()]
    manquants = OUTILS_EXPORT - set(decouverts)
    if manquants:
        raise RuntimeError(f"Outils MCP manquants : {', '.join(sorted(manquants))}")
    trace = _trace(state, f"timeline_export -> {len(decouverts)} outils MCP découverts : {', '.join(decouverts)}")

    planning = _appel_mcp(trace, "compute_timeline", tasks=state["tasks"],
                          start_date=state["start_date"], deadline=deadline)
    timeline, retard = planning["timeline"], planning["late_days"]
    projet = {"project_name": nom, "timeline": timeline}
    return {
        "timeline": timeline,
        "late_days": retard,
        "json_path": _appel_mcp(trace, "save_tasks_json", project_name=nom, tasks=timeline),
        "report_path": _appel_mcp(trace, "export_markdown_report", **projet, plan=state["plan"], mode=state["mode_used"]),
        "ics_path": _appel_mcp(trace, "export_calendar_ics", **projet),
        "csv_path": _appel_mcp(trace, "export_jira_csv", **projet),
        "email_path": _appel_mcp(trace, "export_email_draft", **projet, team=state.get("team", []),
                                 deadline=deadline, late_days=retard),
        "trace": trace,
    }


def route_mode(state: ProjectState) -> str:
    """Après l'orchestrateur : branche privée ou publique."""
    return "confidential_agent" if state["is_confidential"] else "planner"


def route_review(state: ProjectState) -> str:
    """Après la validation : export, ou retour vers l'agent de la même branche."""
    if state["approved"]:
        return "timeline_export"
    return "confidential_agent" if state["is_confidential"] else "task_splitter"


def build_graph():
    """Assemble et compile le graphe avec une mémoire (requise par interrupt)."""
    g = StateGraph(ProjectState)
    for noeud in (orchestrator, confidential_agent, planner, task_splitter, human_review, timeline_export):
        g.add_node(noeud.__name__, noeud)
    g.add_edge(START, "orchestrator")
    g.add_conditional_edges("orchestrator", route_mode, ["confidential_agent", "planner"])
    g.add_edge("planner", "task_splitter")
    g.add_edge("task_splitter", "human_review")
    g.add_edge("confidential_agent", "human_review")
    g.add_conditional_edges("human_review", route_review, ["timeline_export", "confidential_agent", "task_splitter"])
    g.add_edge("timeline_export", END)
    return g.compile(checkpointer=MemorySaver())


if __name__ == "__main__":
    graphe = build_graph()
    config = {"configurable": {"thread_id": "test-public"}}
    etat = graphe.invoke({
        "project_name": "Demo publique", "is_confidential": False,
        "start_date": date.today().isoformat(), "end_date": (date.today() + timedelta(days=27)).isoformat(),
        "team": ["Frontend Dev", "Backend Dev", "QA Tester"],
        "brief": "Créer un site vitrine pour une association sportive en 4 semaines.",
    }, config)
    print("TRACE :", etat["trace"], "\n\nPLAN :\n" + etat["plan"], "\n\nTÂCHES :", *etat["tasks"], sep="\n")
    etat = graphe.invoke(Command(resume={"approved": True, "feedback": ""}), config)
    print("\nTRACE :", etat["trace"], "\nJSON :", etat["json_path"], "\nMD :", etat["report_path"])
    print("ICS :", etat["ics_path"], "\nCSV :", etat["csv_path"], "\nEMAIL :", etat["email_path"])
    print("RETARD :", etat["late_days"], "jour(s)")
