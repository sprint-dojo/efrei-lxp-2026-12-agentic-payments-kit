"""Ce que le kit demande au réseau de test : un solde, une transaction, et si le facilitator le sert.

Deux services publics, dont les adresses sont des réglages (equipe/reglages.toml) :

- le point d'accès au réseau, qui répond en JSON-RPC, la langue des chaînes
  EVM. Le kit y lit le solde d'un portefeuille et le reçu d'une transaction ;
- le facilitator public, à qui le kit demande ce qu'il sait faire
  (GET /supported), comme le fait le vendeur à son premier paiement.

Le kit n'y envoie rien qui engage : ni clé, ni signature, ni transaction. Le
règlement, lui, passe par le vendeur et son facilitator, comme sur le réseau
local. Chaque panne se dit en une ou deux phrases, ce qui ne va pas puis quoi
faire, avec le rappel que le réseau local marche sans connexion.
"""

import time

import httpx

DELAI_S = 15  # le plus long qu'on attend une réponse, pour une demande
REPLI = "En attendant, --reseau local marche sans connexion."

# balanceOf(address), la fonction des jetons ERC-20 qui donne un solde : ses
# quatre premiers octets, l'empreinte de son nom, disent au contrat laquelle on appelle.
BALANCE_OF = "0x70a08231"


class Injoignable(Exception):
    """Un service du réseau de test qui ne répond pas, ou pas comme il faut."""

    def __init__(self, cause, que_faire):
        super().__init__(cause)
        self.cause, self.que_faire = cause, que_faire


def joindre(nom, url, envoyer):
    """La réponse de envoyer(), ou Injoignable avec la cause, en une phrase."""
    try:
        reponse = envoyer()
    except httpx.TimeoutException:
        raise Injoignable(f"{nom} ({url}) n'a pas répondu en {DELAI_S} secondes.",
                          f"relance dans une minute ; si cela dure, le réseau de la salle le filtre peut-être. {REPLI}") from None
    except httpx.HTTPError as panne:
        raise Injoignable(f"{nom} ({url}) ne répond pas ({type(panne).__name__}).",
                          f"vérifie ta connexion, puis son adresse dans equipe/reglages.toml. {REPLI}") from None
    if reponse.status_code == 429:
        raise Injoignable(f"{nom} ({url}) limite les demandes, et en a trop reçu.",
                          f"attends une minute, puis relance. {REPLI}")
    if not reponse.is_success:
        raise Injoignable(f"{nom} ({url}) a répondu {reponse.status_code}.",
                          f"relance dans une minute, ou vérifie son adresse dans equipe/reglages.toml. {REPLI}")
    try:
        return reponse.json()
    except ValueError:
        raise Injoignable(f"{nom} ({url}) a répondu autre chose que du JSON.",
                          f"vérifie son adresse dans equipe/reglages.toml : un portail de wifi peut s'y substituer. {REPLI}") from None


# --- Le point d'accès au réseau ------------------------------------------------


def demander(point_d_acces, methode, *parametres):
    """Le résultat d'une demande JSON-RPC au point d'accès ; Injoignable sinon."""
    corps = {"jsonrpc": "2.0", "id": 1, "method": methode, "params": list(parametres)}
    reponse = joindre("le point d'accès au réseau de test", point_d_acces,
                      lambda: httpx.post(point_d_acces, json=corps, timeout=DELAI_S))
    if not isinstance(reponse, dict) or "error" in reponse or "result" not in reponse:
        erreur = reponse.get("error") if isinstance(reponse, dict) else None
        message = erreur.get("message", "") if isinstance(erreur, dict) else ""
        raise Injoignable(f"le point d'accès au réseau de test a refusé la demande {methode}{' : ' + message if message else ''}.",
                          f"relance dans une minute. {REPLI}")
    return reponse["result"]


def verifier(point_d_acces, reseau):
    """Le point d'accès sert bien ce réseau-là, et pas un autre. Injoignable sinon."""
    attendu = int(reseau.identifiant.split(":")[1])
    servi = int(demander(point_d_acces, "eth_chainId"), 16)
    if servi != attendu:
        raise Injoignable(
            f"le point d'accès {point_d_acces} sert la chaîne {servi}, pas {reseau.nom} ({attendu}).",
            f"remets dans equipe/reglages.toml l'adresse point_d_acces du kit. {REPLI}",
        )


def solde(point_d_acces, reseau, adresse):
    """Le solde d'une adresse dans le jeton du réseau, en plus petites unités."""
    donnees = BALANCE_OF + adresse.lower().removeprefix("0x").rjust(64, "0")
    return int(demander(point_d_acces, "eth_call", {"to": reseau.jeton, "data": donnees}, "latest"), 16)


def recu(point_d_acces, transaction):
    """Le reçu d'une transaction, tel que le point d'accès le donne ; None si elle n'est pas encore dans un bloc."""
    return demander(point_d_acces, "eth_getTransactionReceipt", transaction)


def attendre(condition, limite_s, pas_s=2):
    """Rappelle condition() jusqu'à ce qu'elle rende autre chose que None, au plus limite_s secondes."""
    fin = time.monotonic() + limite_s
    while True:
        valeur = condition()
        if valeur is not None or time.monotonic() >= fin:
            return valeur
        time.sleep(pas_s)


# --- Le facilitator -------------------------------------------------------------


def declare(facilitator, reseau):
    """Le facilitator répond et déclare ce réseau pour le schéma exact. Injoignable sinon."""
    reponse = joindre("le facilitator", facilitator,
                      lambda: httpx.get(f"{facilitator}/supported", timeout=DELAI_S, follow_redirects=True))
    sortes = reponse.get("kinds", []) if isinstance(reponse, dict) else []
    if not any(isinstance(s, dict) and s.get("scheme") == "exact" and s.get("network") == reseau.identifiant for s in sortes):
        raise Injoignable(
            f"le facilitator {facilitator} répond, mais ne déclare pas le réseau {reseau.nom} ({reseau.identifiant}).",
            f"remets dans equipe/reglages.toml l'adresse facilitator du kit. {REPLI}",
        )
