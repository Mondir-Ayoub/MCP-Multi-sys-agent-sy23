# CLAUDE.md — Règles du projet (Assistant de gestion de projet multi-agents)

## Contexte
Projet académique réalisé en monôme en 1 jour (soutenance orale = 70 % de la note).
Objectif : un prototype minimaliste, modulaire, fonctionnel et facile à expliquer ligne par ligne.

## Stack imposée
- Python 3.11+
- LangGraph (orchestration des agents + 1 interruption Human-in-the-Loop)
- MCP Python SDK (`FastMCP`) : un seul serveur `mcp_server.py`
- IA hybride :
  - Cloud : Google AI Studio (modèle lu depuis la variable d'environnement `GEMINI_MODEL`)
  - Local (confidentiel) : Mistral 7B via Ollama (`OLLAMA_BASE_URL`, `OLLAMA_MODEL`)
- Interface : Streamlit (1 seul fichier `app.py`)
- Déploiement : Docker (`Dockerfile` + `docker-compose.yml`) pour l'app et MCP uniquement. Ollama reste sur la machine hôte.

## Architecture stricte (NE PAS ajouter de fichiers sans demander)
- `llm_router.py` : switch cloud (Gemini) vs local (Ollama Mistral 7B)
- `mcp_server.py` : 4 outils Python simples (`save_tasks_json`, `compute_timeline`, `export_markdown_report`, `read_confidential_note`)
- `graph.py` : `ProjectState` typé + 4 nœuds/agents (`orchestrator`, `planner`, `task_splitter`, `timeline_export`) + 1 checkpoint HITL
- `app.py` : interface Streamlit minimale (brief, case "Confidentiel", bouton Run, Approbation/Révision)
- `outputs/` : JSON et rapports Markdown générés
- `private_notes/` : notes confidentielles locales de test

## Règles de code
- Code minimal, lisible, sans over-engineering (pas de classes abstraites, pas de design patterns complexes, pas de base de données).
- Fonctions courtes (≤ 35 lignes), type hints simples, docstrings brèves en français.
- Aucune clé API en dur : utiliser `.env` + `python-dotenv`.
- Vérifier les imports réels des paquets installés (`langgraph`, `mcp`, `langchain-google-genai`, `langchain-ollama`) avant d'écrire du code.
- À chaque étape : expliquer brièvement comment tester le module créé et ne jamais modifier les autres fichiers inutilement.