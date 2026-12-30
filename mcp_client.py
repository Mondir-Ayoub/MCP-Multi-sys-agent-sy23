"""Client MCP : lance mcp_server.py et dialogue avec lui en stdio."""

import asyncio
import json
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters, stdio_client

SERVEUR = Path(__file__).resolve().parent / "mcp_server.py"
DELAI_MAX = 30  # secondes par requête


async def _avec_session(action: Callable[[ClientSession], Awaitable[Any]]) -> Any:
    """Démarre le serveur, ouvre une session, exécute l'action, puis arrête le serveur."""
    params = StdioServerParameters(command=sys.executable, args=[str(SERVEUR)])
    async with stdio_client(params) as (lecture, ecriture):
        async with ClientSession(lecture, ecriture, read_timeout_seconds=DELAI_MAX) as session:
            await session.initialize()  # poignée de main du protocole MCP
            return await action(session)


def list_mcp_tools() -> list[dict]:
    """Découvre les outils exposés par le serveur (nom et description)."""
    reponse = asyncio.run(_avec_session(lambda session: session.list_tools()))
    return [{"name": outil.name, "description": outil.description or ""} for outil in reponse.tools]


def call_mcp_tool(tool_name: str, arguments: dict) -> str | dict | list:
    """Appelle un outil du serveur et retourne son résultat Python."""
    reponse = asyncio.run(_avec_session(lambda session: session.call_tool(tool_name, arguments)))
    texte = "\n".join(bloc.text for bloc in reponse.content if bloc.type == "text")
    if reponse.is_error:
        raise RuntimeError(f"Outil MCP {tool_name} : {texte}")
    donnees = reponse.structured_content
    if donnees is not None:  # une valeur simple (str, list) arrive sous la forme {"result": valeur}
        return donnees["result"] if set(donnees) == {"result"} else donnees
    try:
        return json.loads(texte)
    except json.JSONDecodeError:
        return texte


if __name__ == "__main__":
    outils = list_mcp_tools()
    print(f"{len(outils)} outils découverts via stdio :")
    for outil in outils:
        print(f"- {outil['name']} : {outil['description'].splitlines()[0]}")
    taches = [{"title": "Analyse", "effort_days": 3}, {"title": "Dev", "effort_days": 5}]
    print("\ncompute_timeline ->", call_mcp_tool(
        "compute_timeline", {"tasks": taches, "start_date": "2027-01-04", "deadline": "2027-01-08"}))
