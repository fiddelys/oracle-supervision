#!/usr/bin/env python3
"""Agent de supervision hébergé, exécuté sans ce PC (GitHub Actions, cron).

Il envoie un message WhatsApp via l'API UnlimitedMessaging depuis le compte
`supervision oracle` (accountId). Les secrets ne sont jamais écrits dans le dépôt :
    UM_API_KEY   : jeton API
    UM_ACCOUNT_ID: identifiant du compte expéditeur
    UM_PHONE     : numéro destinataire (format international)

Si UM_METRICS_URL est définie, l'agent récupère un JSON de métriques et n'envoie
un message que lorsqu'un seuil est dépassé. Sinon, il envoie un message de
présence (heartbeat), ce qui garantit qu'un message part même PC éteint.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "python"))
from core import etat_pc  # noqa: E402

API = "https://api.unlimitedmessaging.app/message"


def env(name: str, defaut: str = "") -> str:
    """Lit une variable d'environnement."""
    return os.environ.get(name, defaut)


def charger_metriques(url: str) -> dict:
    """Récupère les métriques depuis une URL JSON publique ou privée."""
    if not url:
        return {}
    try:
        with urlopen(url, timeout=20) as reponse:
            donnees = json.loads(reponse.read().decode("utf-8"))
        return donnees if isinstance(donnees, dict) else {}
    except Exception as exc:
        print("Métriques indisponibles : " + str(exc)[:120])
        return {}


def construire_message(metriques: dict) -> str | None:
    """Construit le message, ou renvoie None si tout est normal."""
    horodatage = datetime.now(timezone.utc).isoformat(timespec="seconds")
    prefixe = "🔮 ORACLE | "
    if not metriques:
        # Pas de métriques : message de présence, volontairement espacé.
        intervalle = max(1, int(env("UM_HEARTBEAT_MINUTES", "10")))
        minute = datetime.now(timezone.utc).minute
        if minute % intervalle != 0:
            return None
        return (
            prefixe + "ℹ️ INFO — Supervision hébergée active\n"
            "Hôte : cloud (PC local éteint)\n"
            "Heure : " + horodatage + "\n"
            "Détail : le service de notification fonctionne."
        )

    lignes: list[str] = []
    disque = float(metriques.get("disque_pct", 0))
    tablespace = float(metriques.get("tablespace_pct", 0))
    sessions = int(metriques.get("sessions", 0))
    if disque >= float(env("UM_SEUIL_DISQUE", "80")):
        lignes.append("⚠️ WARNING — Espace disque : " + str(disque) + " %")
    if tablespace >= float(env("UM_SEUIL_TABLESPACE", "85")):
        lignes.append("🚨 CRITICAL — Tablespace : " + str(tablespace) + " %")
    if sessions >= int(env("UM_SEUIL_SESSIONS", "150")):
        lignes.append("⚠️ WARNING — Sessions : " + str(sessions))
    if not lignes:
        return None
    return prefixe + "\n".join(lignes) + "\nHeure : " + horodatage


def envoyer(message: str) -> tuple[bool, str]:
    """Envoie le message via l'API avec l'accountId du compte expéditeur."""
    corps: dict = {
        "recipient": "+" + env("UM_PHONE").replace("+", "").replace(" ", ""),
        "text": message,
    }
    if env("UM_ACCOUNT_ID"):
        corps["accountId"] = env("UM_ACCOUNT_ID")
    requete = Request(
        API,
        data=json.dumps(corps).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + env("UM_API_KEY"),
            "Content-Type": "application/json",
            "User-Agent": "ProjetSupervision/1.0",
            "X-UM-Agent": "opencode",
            "X-UM-Language": "python",
        },
        method="POST",
    )
    try:
        with urlopen(requete, timeout=30) as reponse:
            return True, reponse.read().decode("utf-8", errors="replace")[:200]
    except Exception as exc:
        return False, str(exc)[:200]


def main() -> int:
    """Point d'entrée."""
    if not env("UM_API_KEY") or not env("UM_PHONE"):
        print("Variables UM_API_KEY et UM_PHONE requises.")
        return 2
    etat = etat_pc.lire()
    timeout = max(2, int(env("UM_PC_TIMEOUT_MINUTES", "10")))
    try:
        derniere_vue = datetime.fromisoformat(etat.get("derniere_vue", ""))
        age = (datetime.now(timezone.utc) - derniere_vue).total_seconds() / 60
    except ValueError:
        age = timeout + 1
    hors_ligne = age > timeout
    statut = str(etat.get("statut", "")).upper()

    prefixe = "🔮 ORACLE | "
    if hors_ligne and statut != "HORS_LIGNE":
        message = (
            prefixe + "🚨 CRITICAL — PC local hors ligne\n"
            "🆔 Incident : PC-HORS-LIGNE\n"
            "📍 Objet : PC-JEAN / signal de vie\n"
            "💾 Base : Oracle-FREE (plus de mesure locale)\n"
            "🖥️ Hôte : cloud\n"
            "📊 Détail : Aucun signal du PC depuis " + str(round(age)) + " minutes.\n"
            "⏱️ Heure : " + datetime.now(timezone.utc).isoformat(timespec="seconds") + "\n"
            "🔧 Action : Allumer le PC ou vérifier la tâche OracleSupervision1min."
        )
        reussi, detail = envoyer(message)
        etat["statut"] = "HORS_LIGNE"
        try:
            etat_pc.ecrire(etat)
        except Exception as exc:
            print("Etat non écrit : " + str(exc)[:100])
        print(("OK — " if reussi else "ECHEC — ") + detail)
        return 0 if reussi else 1
    if not hors_ligne and statut == "HORS_LIGNE":
        message = (
            prefixe + "✅ RÉTABLI — PC local de nouveau en ligne\n"
            "📍 Objet : PC-JEAN / signal de vie\n"
            "📊 Détail : signal de vie reçu à nouveau.\n"
            "⏱️ Heure : " + datetime.now(timezone.utc).isoformat(timespec="seconds")
        )
        reussi, detail = envoyer(message)
        etat["statut"] = "EN_LIGNE"
        try:
            etat_pc.ecrire(etat)
        except Exception as exc:
            print("Etat non écrit : " + str(exc)[:100])
        print(("OK — " if reussi else "ECHEC — ") + detail)
        return 0 if reussi else 1

    message = construire_message(charger_metriques(env("UM_METRICS_URL")))
    if message is None:
        print("Aucune alerte : indicateurs normaux.")
        return 0
    reussi, detail = envoyer(message)
    print(("OK — " if reussi else "ECHEC — ") + detail)
    return 0 if reussi else 1


if __name__ == "__main__":
    sys.exit(main())
