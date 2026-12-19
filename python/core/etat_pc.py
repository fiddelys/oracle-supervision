r"""État du PC local partagé entre le PC et le cloud via le dépôt GitHub.

Le PC écrit un « signal de vie » (derniere_vue) dans data/etat_pc.json.
Le cloud lit ce fichier : si la date est trop ancienne, le PC est considéré
comme hors ligne ; dès qu'il redevient récent, un message de rétablissement
est envoyé.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

DEPOT = "fiddelys/oracle-supervision"
CHEMIN = "data/etat_pc.json"
API = "https://api.github.com/repos/" + DEPOT + "/contents/" + CHEMIN


def jeton_github() -> str:
    """Renvoie le jeton GitHub (environnement en cloud, gh CLI en local)."""
    if os.environ.get("GH_TOKEN"):
        return os.environ["GH_TOKEN"]
    try:
        return subprocess.check_output(
            [r"C:\Program Files\GitHub CLI\gh.exe", "auth", "token"], text=True
        ).strip()
    except Exception:
        return ""


def _requete(methode: str, corps: dict | None = None) -> dict:
    """Appelle l'API GitHub Contents."""
    entetes = {
        "Authorization": "Bearer " + jeton_github(),
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "ProjetSupervision/1.0",
    }
    donnees = json.dumps(corps).encode("utf-8") if corps is not None else None
    if donnees:
        entetes["Content-Type"] = "application/json"
    requete = Request(API, data=donnees, headers=entetes, method=methode)
    with urlopen(requete, timeout=60) as reponse:
        contenu = reponse.read().decode("utf-8")
    return json.loads(contenu) if contenu else {}


def lire() -> dict:
    """Lit l'état du PC. Renvoie {} si le fichier n'existe pas encore."""
    try:
        reponse = _requete("GET")
    except HTTPError as exc:
        if exc.code == 404:
            return {}
        raise
    return json.loads(base64.b64decode(reponse["content"]).decode("utf-8"))


def ecrire(donnees: dict) -> None:
    """Écrit l'état du PC (création ou mise à jour)."""
    existant = None
    try:
        existant = _requete("GET")
    except HTTPError as exc:
        if exc.code != 404:
            raise
    corps = {
        "message": "Mise a jour etat PC",
        "content": base64.b64encode(
            json.dumps(donnees, ensure_ascii=False).encode("utf-8")
        ).decode("ascii"),
    }
    if existant and existant.get("sha"):
        corps["sha"] = existant["sha"]
    _requete("PUT", corps)


def marquer_en_ligne(intervalle_minutes: int = 5) -> bool:
    """Écrit 'derniere_vue' si trop ancien. Renvoie True si mis à jour."""
    etat = lire()
    maintenant = datetime.now(timezone.utc)
    try:
        derniere = datetime.fromisoformat(etat.get("derniere_vue", ""))
        age = (maintenant - derniere).total_seconds() / 60
    except ValueError:
        age = intervalle_minutes + 1
    if age < intervalle_minutes:
        return False
    etat["derniere_vue"] = maintenant.isoformat(timespec="seconds")
    etat.setdefault("statut", "EN_LIGNE")
    ecrire(etat)
    return True
