"""Serveur MCP : 7 outils simples pour la gestion de projet (aucun LLM)."""

import csv
import json
import math
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from mcp.server import MCPServer  # nom de FastMCP depuis mcp 2.x

RACINE = Path(__file__).resolve().parent
OUTPUTS = RACINE / "outputs"
NOTES = RACINE / "private_notes"

mcp = MCPServer("gestion-projet")


def chemin_sortie(project_name: str, suffixe: str) -> Path:
    """Construit un chemin sûr dans outputs/ (caractères spéciaux remplacés par _)."""
    OUTPUTS.mkdir(exist_ok=True)
    nom = re.sub(r"[^\w-]+", "_", project_name).strip("_") or "projet"
    return OUTPUTS / f"{nom}{suffixe}"


@mcp.tool()
def save_tasks_json(project_name: str, tasks: list[dict]) -> str:
    """Sauvegarde les tâches en JSON et retourne le chemin du fichier."""
    chemin = chemin_sortie(project_name, "_tasks.json")
    chemin.write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(chemin)


@mcp.tool()
def compute_timeline(tasks: list[dict], start_date: str, deadline: str = "") -> dict[str, Any]:
    """Enchaîne les tâches en jours calendaires et signale un dépassement de la deadline.

    Retourne {"timeline": tâches datées (fin incluse), "late_days": int, "alert": str}.
    """
    debut = date.fromisoformat(start_date)
    timeline = []
    for tache in tasks:
        jours = max(1, math.ceil(float(tache.get("effort_days") or 1)))
        fin = debut + timedelta(days=jours - 1)
        timeline.append({**tache, "start_date": debut.isoformat(), "end_date": fin.isoformat()})
        debut = fin + timedelta(days=1)
    retard, alerte = 0, ""
    if deadline and timeline:
        retard = max(0, (fin - date.fromisoformat(deadline)).days)
    if retard:
        alerte = f"Fin prévue le {fin.isoformat()} : {retard} jour(s) après la deadline du {deadline}."
    return {"timeline": timeline, "late_days": retard, "alert": alerte}


@mcp.tool()
def export_markdown_report(project_name: str, plan: str, timeline: list[dict], mode: str) -> str:
    """Génère le rapport Markdown du projet et retourne le chemin du fichier."""
    lignes = [
        f"# Rapport de projet : {project_name}", "",
        f"**Mode :** {mode}", "",
        "## Plan", "", plan, "",
        "## Planning", "",
        "| Tâche | Assigné à | Effort (jours) | Début | Fin |",
        "|---|---|---|---|---|",
    ]
    for t in timeline:
        valeurs = [t.get("title", "Sans titre"), t.get("assignee", "À assigner"), t.get("effort_days", 1),
                   t.get("start_date", ""), t.get("end_date", "")]
        cellules = [str(v).replace("|", "\\|").replace("\n", " ") for v in valeurs]
        lignes.append(f"| {' | '.join(cellules)} |")
    chemin = chemin_sortie(project_name, "_report.md")
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return str(chemin)


def ligne_ics(champ: str, valeur: str) -> str:
    """Échappe une valeur et coupe la ligne à 75 octets, comme l'exige le format iCalendar."""
    valeur = valeur.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    lignes, courante = [], ""
    for caractere in f"{champ}:{valeur}":
        if len((courante + caractere).encode("utf-8")) > 75:
            lignes.append(courante)
            courante = " "  # une ligne de suite commence par un espace
        courante += caractere
    return "\r\n".join(lignes + [courante])


@mcp.tool()
def export_calendar_ics(project_name: str, timeline: list[dict]) -> str:
    """Génère un calendrier .ics (un événement par tâche) et retourne son chemin."""
    maintenant = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lignes = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Gestion de projet//FR"]
    for i, t in enumerate(timeline, start=1):
        role = t.get("assignee", "À assigner")
        lendemain = date.fromisoformat(t["end_date"]) + timedelta(days=1)  # DTEND est exclu en iCalendar
        lignes += [
            "BEGIN:VEVENT",
            f"UID:{uuid.uuid5(uuid.NAMESPACE_URL, f'{project_name}-{i}')}",
            f"DTSTAMP:{maintenant}",
            f"DTSTART;VALUE=DATE:{t['start_date'].replace('-', '')}",
            f"DTEND;VALUE=DATE:{lendemain.strftime('%Y%m%d')}",
            ligne_ics("SUMMARY", f"{t.get('title', 'Sans titre')} ({role})"),
            ligne_ics("DESCRIPTION", f"Projet : {project_name}\nRôle assigné : {role}"),
            "END:VEVENT",
        ]
    chemin = chemin_sortie(project_name, "_calendar.ics")
    chemin.write_bytes("\r\n".join(lignes + ["END:VCALENDAR", ""]).encode("utf-8"))
    return str(chemin)


@mcp.tool()
def export_jira_csv(project_name: str, timeline: list[dict]) -> str:
    """Génère un CSV importable dans Jira/Trello et retourne son chemin."""
    priorites = {"haute": "High", "moyenne": "Medium", "basse": "Low"}
    chemin = chemin_sortie(project_name, "_jira.csv")
    with chemin.open("w", encoding="utf-8", newline="") as fichier:
        writer = csv.writer(fichier)
        writer.writerow(["Summary", "Priority", "Assignee", "Effort Days", "Start Date", "Due Date"])
        for t in timeline:
            priorite = priorites.get(str(t.get("priority", "")).lower(), "Medium")
            writer.writerow([t.get("title", "Sans titre"), priorite, t.get("assignee", ""),
                             t.get("effort_days", 1), t["start_date"], t["end_date"]])
    return str(chemin)


@mcp.tool()
def export_email_draft(project_name: str, team: list[str], timeline: list[dict], deadline: str, late_days: int) -> str:
    """Génère un brouillon d'email de lancement (.txt) et retourne son chemin."""
    lignes = [f"Objet : Lancement du projet {project_name}", "", "Bonjour à toutes et à tous,", "",
              f"Le projet {project_name} démarre. Voici la répartition des tâches."]
    if timeline:
        lignes.append(f"Période prévue : du {timeline[0]['start_date']} au {timeline[-1]['end_date']}.")
    if deadline:
        lignes.append(f"Deadline : {deadline}.")
    if late_days:
        lignes.append(f"Attention : le planning dépasse la deadline de {late_days} jour(s).")
    roles = list(dict.fromkeys(team + [t.get("assignee", "À assigner") for t in timeline]))
    for role in roles:
        lignes += ["", f"{role} :"]
        taches = [t for t in timeline if t.get("assignee", "À assigner") == role]
        lignes += [f"- {t.get('title', 'Sans titre')} (du {t['start_date']} au {t['end_date']})" for t in taches]
        if not taches:
            lignes.append("- Aucune tâche pour le moment")
    lignes += ["", "Merci de signaler toute contrainte avant le démarrage.", "", "Cordialement,"]
    chemin = chemin_sortie(project_name, "_email.txt")
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return str(chemin)


@mcp.tool()
def read_confidential_note(filename: str) -> str:
    """Lit une note texte de private_notes/ et retourne son contenu."""
    chemin = (NOTES / filename).resolve()
    if not chemin.is_relative_to(NOTES):  # bloque ../ et les chemins absolus
        raise ValueError("Accès refusé : fichier hors de private_notes/")
    return chemin.read_text(encoding="utf-8")


if __name__ == "__main__":
    mcp.run()
