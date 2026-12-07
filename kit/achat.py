"""Un achat tracé : `uv run kit payer <url>`, le cœur de l'essai, et les achats de l'agent.

Le kit appelle payer(url) de equipe/acheteur.py, écoute les échanges HTTP de
l'appel (kit/journal.py), puis écrit une trace dans traces/paiements/<jour>/ :
les champs communs, puis les événements. La trace s'écrit même si l'appel
échoue ou est interrompu.

L'agent de l'équipe achète par par_l_agent(url) : le même achat, tracé de
même, avec agent_id égal à l'équipe suivie de /agent (SPEC § 7.6).
"""

import traceback
from contextlib import contextmanager

from kit import RACINE, chargeur, journal, portefeuilles, traces

STATUTS = ("paye", "gratuit", "refuse", "erreur")


def erreur(motif):
    return {"statut": "erreur", "contenu": "", "recu": {}, "motif": motif}


def conforme(resultat):
    """payer(url) rend-il le contrat de SPEC § 5.4 ?"""
    return (isinstance(resultat, dict) and set(resultat) == {"statut", "contenu", "recu", "motif"}
            and resultat["statut"] in STATUTS)


def appeler(url, racine=RACINE, detail=False):
    """Le résultat de payer(url), toujours au contrat : une erreur du code de l'équipe devient le statut erreur."""
    import httpx

    try:
        resultat = chargeur.charger("acheteur", racine).payer(url)
    except portefeuilles.PortefeuilleRefuse as refus:
        return erreur(str(refus))
    except httpx.TimeoutException:
        return erreur(f"{url} n'a pas répondu à temps. Le vendeur, ou son facilitator, est-il lancé ?")
    except httpx.HTTPError as panne:
        return erreur(f"personne ne répond à {url} ({type(panne).__name__}). Lance le vendeur : uv run kit vendeur")
    except Exception as panne:
        if detail:
            traceback.print_exc()
        if isinstance(panne, chargeur.ChargementImpossible):
            return erreur(str(panne))
        return erreur(f"payer(url) a levé {type(panne).__name__} : {panne}. Relance avec --detail pour voir la trace.")
    if not conforme(resultat):
        return erreur("payer(url) doit rendre un dictionnaire aux quatre champs statut, contenu, recu et motif ; "
                      f"statut vaut {', '.join(STATUTS)}. Regarde equipe/acheteur.py.")
    return resultat


def acheter(url, racine=RACINE, tracer=True, detail=False, role="acheteur"):
    """(résultat, événements, écoute) d'un appel à payer(url) ; tracer : écrire la trace ; role : qui achète."""
    agent = f"{traces.lire_equipe(racine) or ''}/{role}"
    resultat, notes = None, {}

    def noter(trace):
        trace.noter(evenements=journal.evenements(ecoute, resultat, agent))
        if resultat and resultat["statut"] == "erreur":
            trace.noter(erreur=ecoute.taire(resultat["motif"]))
        notes["evenements"] = trace.champs["evenements"]

    with traces.tracer(journal.PAIEMENT, racine) if tracer else Brouillon() as trace:
        with journal.ecouter() as ecoute:
            try:
                resultat = appeler(url, racine, detail)
            finally:
                noter(trace)  # même sur Ctrl+C : la trace dit ce qui s'est passé jusque-là
    return resultat, notes["evenements"], ecoute


class Brouillon:
    """Une trace qui ne s'écrit pas : le contrôle joue l'essai sans laisser de trace."""

    def __enter__(self):
        self.champs = {}
        return self

    def __exit__(self, *_):
        return False

    def noter(self, **champs):
        self.champs.update(champs)


# --- Les achats de l'agent -------------------------------------------------------

# La mission en cours : où écrire les traces des achats de l'agent, --detail,
# et la liste où kit/mission.py les relève. pour_l_agent() la règle.
_mission = {"racine": RACINE, "detail": False, "achats": []}


@contextmanager
def pour_l_agent(racine=RACINE, detail=False):
    """Le temps du bloc, les achats de l'agent se tracent sous racine ; rend la liste où ils se relèvent.

    Chaque entrée de la liste : (résultat, événements, écoute) d'un achat.
    """
    global _mission
    avant, _mission = _mission, {"racine": racine, "detail": detail, "achats": []}
    try:
        yield _mission["achats"]
    finally:
        _mission = avant


def par_l_agent(url):
    """Un achat de l'agent : payer(url) de equipe/acheteur.py, au contrat, tracé avec agent_id <équipe>/agent.

    Chaque texte du résultat est rendu sans la signature : il part au modèle.
    """
    resultat, evenements, ecoute = acheter(url, _mission["racine"], detail=_mission["detail"], role="agent")
    _mission["achats"].append((resultat, evenements, ecoute))
    return {nom: ecoute.taire(valeur) if isinstance(valeur, str) else valeur for nom, valeur in resultat.items()}


# --- Dire un achat -----------------------------------------------------------------


def montant(recu):
    """« 0.01 LOCAL » : le montant d'un reçu, en unités lisibles ; vide sans reçu."""
    if not recu:
        return ""
    jeton, valeur = journal.lisible({"asset": recu.get("jeton", ""), "network": recu.get("reseau", ""),
                                     "amount": recu.get("montant", "0")})
    return f"{valeur} {jeton}"


def decrire_recu(recu):
    """« 0.01 LOCAL à 0x…, réseau eip155:402402, transaction 0x… »."""
    return (f"{montant(recu)} à {recu.get('destinataire', '')}, réseau {recu.get('reseau', '')}, "
            f"paiement {recu.get('paiement', '')}, transaction {recu.get('transaction', '') or 'aucune'}")


def raison_courte(raison, longueur=80):
    """Une raison de refus en quelques mots : sa première ligne, sans le détail qui suit « : ».

    Un code du protocole, comme invalid_exact_evm_insufficient_balance, reste
    tel quel. Un message inconnu peut faire des lignes : --detail le montre en entier.
    """
    lignes = str(raison).strip().splitlines()
    tete = lignes[0].split(": ", 1)[0].strip() if lignes else ""
    return tete if len(tete) <= longueur else tete[:longueur].rstrip() + "…"


def commande(arguments, options):
    """uv run kit payer <url> : affiche la réponse et le reçu, rend 0 si payé ou gratuit."""
    if len(arguments) != 1:
        print("Usage : uv run kit payer <url>, par exemple : uv run kit payer http://127.0.0.1:4021/proverbe")
        return 1
    url = arguments[0]
    print(f"Achat de {url}")
    resultat, _, ecoute = acheter(url, detail="--detail" in options)
    taire = ecoute.taire
    if resultat["contenu"]:
        print(f"  Réponse : {taire(resultat['contenu'])[:500]}")
    if resultat["recu"]:
        print(f"  Reçu : {taire(decrire_recu(resultat['recu']))}")
    if resultat["statut"] in ("paye", "gratuit"):
        print(f"RÉUSSITE : {'payé' if resultat['statut'] == 'paye' else 'gratuit, rien à payer'}")
        return 0
    motif = taire(resultat["motif"])
    if resultat["statut"] == "refuse":
        # Une raison de refus inconnue peut être longue : en quelques mots, sauf avec --detail.
        if "--detail" in options or raison_courte(motif) == motif.strip():
            print(f"ÉCHEC : refusé, {motif}")
        else:
            print(f"ÉCHEC : refusé, {raison_courte(motif)}. Relance avec --detail pour lire la raison entière.")
        return 1
    print(f"ÉCHEC : erreur, {motif}")
    return 1
