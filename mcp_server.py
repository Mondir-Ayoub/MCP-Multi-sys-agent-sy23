"""Serveur MCP : 4 outils simples pour la gestion de projet (aucun LLM)."""

import json
import math
import re
from datetime import date, timedelta
from pathlib import Path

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
def compute_timeline(tasks: list[dict], start_date: str) -> list[dict]:
    """Enchaîne les tâches en jours calendaires et ajoute start_date et end_date (incluse)."""
    debut = date.fromisoformat(start_date)
    timeline = []
    for tache in tasks:
        jours = max(1, math.ceil(float(tache.get("effort_days") or 1)))
        fin = debut + timedelta(days=jours - 1)
        timeline.append({**tache, "start_date": debut.isoformat(), "end_date": fin.isoformat()})
        debut = fin + timedelta(days=1)
    return timeline


@mcp.tool()
def export_markdown_report(project_name: str, plan: str, timeline: list[dict], mode: str) -> str:
    """Génère le rapport Markdown du projet et retourne le chemin du fichier."""
    lignes = [
        f"# Rapport de projet : {project_name}", "",
        f"**Mode :** {mode}", "",
        "## Plan", "", plan, "",
        "## Planning", "",
        "| Tâche | Effort (jours) | Début | Fin |",
        "|---|---|---|---|",
    ]
    for t in timeline:
        valeurs = [t.get("title", "Sans titre"), t.get("effort_days", 1), t.get("start_date", ""), t.get("end_date", "")]
        cellules = [str(v).replace("|", "\\|").replace("\n", " ") for v in valeurs]
        lignes.append(f"| {' | '.join(cellules)} |")
    chemin = chemin_sortie(project_name, "_report.md")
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
