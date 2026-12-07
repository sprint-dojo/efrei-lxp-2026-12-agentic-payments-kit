"""L'agent : `uv run kit agent "<mission>"`, et le cœur de `uv run kit essai --agent` (SPEC § 5.7).

Le kit ne connaît de l'agent que la fonction agir(mission) de
equipe/agent.py. Pendant qu'elle tourne, il relève les requêtes au modèle
(kit/modele.py) et les achats de l'agent (kit/achat.py) ; il affiche chaque
outil demandé et son résultat, en une ligne, puis la réponse du modèle et le
bilan : requêtes, jetons, achats, montant payé.

Il écrit une trace d'agent dans traces/agents/<jour>/ (SPEC § 7.6), même si
la mission échoue ou est interrompue. Elle ne contient ni la clé du modèle,
ni l'invite, ni le texte que les outils rendent au modèle, ni aucune signature.
"""

import json
import traceback
from dataclasses import dataclass
from decimal import Decimal

from kit import RACINE, achat, chargeur, cle, modele, reglages, reseaux, traces

# La trace d'agent : les champs communs, puis ceux de SPEC § 7.6.
AGENT = traces.Sorte("agents", 1, ("modele", "mission", "tours", "reponse", "statut",
                                   "jetons_entree", "jetons_sortie", "call_ids"))

STATUTS = ("termine", "limite", "erreur")

# Une ligne d'outil, à l'écran, au plus : le résultat entier part au modèle, pas à l'écran.
LARGEUR = 160


class Refus(Exception):
    """Ce qui empêche de lancer l'agent : réglages, clé, services. Le message dit quoi faire."""


@dataclass
class Bilan:
    resultat: dict  # les quatre champs de agir(mission)
    requetes: int  # les requêtes envoyées au modèle
    jetons_entree: int
    jetons_sortie: int
    achats: list  # (résultat, événements, écoute) de chaque achat de l'agent
    taire: object  # taire(texte) : le texte sans aucune signature des achats

    def payes(self):
        """Les achats que le facilitator a réglés, d'après leurs événements."""
        return [a for a in self.achats if any(e["event"] == "payment" and e["payment_status"] == "success" for e in a[1])]


def erreur(motif):
    return {"statut": "erreur", "reponse": "", "achats": [], "motif": motif}


def conforme(resultat):
    """agir(mission) rend-il le contrat de SPEC § 5.7 ?"""
    return (isinstance(resultat, dict) and set(resultat) == {"statut", "reponse", "achats", "motif"}
            and resultat["statut"] in STATUTS and isinstance(resultat["achats"], list))


def lire_reglages(racine=RACINE):
    """Les réglages, ceux de l'agent compris ; Refus s'ils ne vont pas."""
    try:
        reglage = reglages.lire(racine)
        reglages.agent_valide(reglage)
    except (reglages.ReglagesIllisibles, reseaux.ReseauRefuse) as refus:
        raise Refus(str(refus)) from None
    return reglage


def services(reglage):
    """Le vendeur de l'équipe et, sur le réseau local, le facilitator de poche tournent-ils ? Refus sinon."""
    import httpx

    attendus = [(f"http://127.0.0.1:{reglage.port_vendeur or 4021}", "le vendeur", "uv run kit vendeur")]
    if reglage.reseau is reseaux.LOCAL:
        attendus.append((reglage.facilitator, "le facilitator de poche", "uv run kit facilitator"))
    for url, nom, lancer in attendus:
        try:
            httpx.get(url, timeout=5)
        except httpx.HTTPError:
            raise Refus(f"{nom} ne tourne pas sur {url}, et l'agent en a besoin. Lance-le dans un autre terminal : {lancer}") from None


# La cagnotte de l'équipe est le plafond de dépense de sa clé (SPEC § 8). Quand elle
# est vide, le fournisseur refuse les requêtes ; d'après sa documentation (pages
# « Claude API errors » et « Rate limits », lues le 8 décembre 2026), il répond :
# - pour un plafond fixé à l'organisation ou à l'espace de travail de la clé : 400,
#   invalid_request_error, avec un message qui commence par l'une de ces phrases ;
PLAFOND_FIXE = ("You have reached your specified API usage limits",
                "You have reached your specified workspace API usage limits")
# - pour le plafond mensuel du palier de l'organisation : 429, rate_limit_error, avec ce
#   code ; la bibliothèque connaît aussi le plafond d'un contrat ;
PLAFOND_DU_PALIER = ("enforced_spend_limit_reached", "contract_spend_limit_reached")
# - pour un problème de facturation ou de paiement : 402, billing_error.
CAGNOTTE = ("le fournisseur du modèle refuse la requête : la cagnotte de ton équipe est épuisée ou plafonnée. "
            "Écris une demande de rallonge dans JOURNAL.md, sous « Demandes de rallonge », et préviens l'animateur.")


def cagnotte_vide(panne):
    """Le fournisseur refuse-t-il la requête parce que la cagnotte de l'équipe est épuisée ou plafonnée ?"""
    import anthropic

    if isinstance(panne, anthropic.PaymentRequiredError):
        return True
    if isinstance(panne, anthropic.RateLimitError):
        return panne.error_code in PLAFOND_DU_PALIER
    return isinstance(panne, anthropic.BadRequestError) and (panne.api_message or "").startswith(PLAFOND_FIXE)


def traduire(panne, reglage):
    """Une erreur de la bibliothèque du fournisseur, en une ou deux phrases."""
    import anthropic

    reseau_filtre = "si cela dure, le réseau de la salle le filtre peut-être ; un partage de connexion règle souvent la question."
    if isinstance(panne, anthropic.APITimeoutError):
        return f"le modèle n'a pas répondu en {modele.DELAI_S} secondes. Relance ; {reseau_filtre}"
    if isinstance(panne, anthropic.APIConnectionError):
        return f"le fournisseur du modèle ne répond pas ({modele.ADRESSE}). Vérifie ta connexion ; {reseau_filtre}"
    if cagnotte_vide(panne):  # avant RateLimitError, dont le plafond du palier est un cas
        return CAGNOTTE
    if isinstance(panne, anthropic.AuthenticationError):
        return "le fournisseur du modèle refuse la clé enregistrée sur cette machine. Remplace-la : uv run kit cle"
    if isinstance(panne, anthropic.PermissionDeniedError):
        return "le fournisseur du modèle refuse cette requête à cette clé (403). Montre le message à l'animateur."
    if isinstance(panne, anthropic.NotFoundError):
        return (f"le fournisseur du modèle ne connaît pas le modèle {reglage.modele!r}. "
                "Corrige modele dans la rubrique [agent] de equipe/reglages.toml.")
    if isinstance(panne, anthropic.RateLimitError):
        return "le fournisseur du modèle limite les requêtes de cette clé, et en a trop reçu. Attends une minute, puis relance."
    if isinstance(panne, anthropic.InternalServerError):
        return f"le fournisseur du modèle est en panne ou surchargé ({panne.status_code}). Relance dans une minute."
    if isinstance(panne, anthropic.APIStatusError):
        message = panne.body.get("error", {}).get("message", "") if isinstance(panne.body, dict) else ""
        dit = f" : {achat.raison_courte(message)}" if message else ""
        return f"le fournisseur du modèle refuse la requête ({panne.status_code}){dit}. Montre le message à l'animateur."
    return None


def appeler(mission, racine=RACINE, detail=False, avant=None):
    """Le résultat de agir(mission), toujours au contrat : un refus ou une erreur deviennent le statut erreur."""
    reglage = None
    try:
        reglage = lire_reglages(racine)
        if not cle.lire():
            raise Refus("aucune clé du modèle sur cette machine, et l'agent en a besoin. Enregistre-la : uv run kit cle")
        if avant:
            avant(reglage)
        resultat = chargeur.charger("agent", racine).agir(mission)
    except Refus as refus:
        return erreur(str(refus))
    except modele.CleAbsente as absente:
        return erreur(str(absente))
    except Exception as panne:
        if detail:
            traceback.print_exc()
        dit = traduire(panne, reglage)
        if dit:
            return erreur(dit)
        if isinstance(panne, chargeur.ChargementImpossible):
            return erreur(str(panne))
        return erreur(f"agir(mission) a levé {type(panne).__name__} : {panne}. Relance avec --detail pour voir la trace.")
    if not conforme(resultat):
        return erreur("agir(mission) doit rendre un dictionnaire aux quatre champs statut, reponse, achats et motif ; "
                      f"statut vaut {', '.join(STATUTS)}. Regarde equipe/agent.py.")
    return resultat


def une_ligne(texte, largeur=LARGEUR):
    texte = " ".join(str(texte).split())
    return texte if len(texte) <= largeur else texte[:largeur - 1] + "…"


def executer(mission, racine=RACINE, detail=False, dire=print, avant=None):
    """Joue une mission ; dire(texte) reçoit chaque outil demandé et son résultat. Rend le Bilan.

    avant(reglage) vérifie ce qui doit tourner avant d'appeler le modèle, et lève Refus sinon.
    La trace d'agent s'écrit en sortie, quoi qu'il arrive.
    """
    nom_du_modele = None
    with traces.tracer(AGENT, racine, mission=mission) as trace:
        with modele.ecouter() as ecoute, achat.pour_l_agent(racine, detail) as achats:
            def taire(texte):
                for _, _, ecoute_achat in achats:
                    texte = ecoute_achat.taire(texte)
                return traces.anonymiser(texte)

            ecoute.dire = lambda outil, texte: dire(une_ligne(taire(f"{outil['nom']} {outil['adresse']} → {texte}")))
            resultat = None
            try:
                nom_du_modele = reglages.lire(racine).modele
            except (reglages.ReglagesIllisibles, reseaux.ReseauRefuse):
                pass
            try:
                resultat = appeler(mission, racine, detail, avant)
            finally:
                for outil in list(ecoute.attente.values()):  # demandés, mais jamais rendus au modèle
                    dire(une_ligne(taire(f"{outil['nom']} {outil['adresse']} → pas de résultat rendu au modèle")))
                trace.noter(
                    modele=nom_du_modele if isinstance(nom_du_modele, str) else None, tours=ecoute.tours,
                    reponse=taire(resultat["reponse"]) if resultat else None,
                    statut=resultat["statut"] if resultat else "erreur",
                    jetons_entree=ecoute.jetons_entree, jetons_sortie=ecoute.jetons_sortie,
                    call_ids=[e[0]["call_id"] for _, e, _ in achats if e and e[0]["call_id"]],
                )
                if resultat and resultat["statut"] != "termine":
                    trace.noter(erreur=taire(resultat["motif"]))
    return Bilan(resultat=resultat, requetes=ecoute.requetes, jetons_entree=ecoute.jetons_entree,
                 jetons_sortie=ecoute.jetons_sortie, achats=list(achats), taire=taire)


# --- Afficher --------------------------------------------------------------------


def compter(nombre, mot):
    return f"{nombre} {mot}{'s' if nombre > 1 else ''}"


def paye(bilan):
    """« 0.01 LOCAL » : la somme des achats réglés, jeton par jeton ; « rien » sans achat réglé."""
    sommes = {}
    for _, evenements, _ in bilan.payes():
        (paiement,) = [e for e in evenements if e["event"] == "payment"]
        sommes[paiement["asset"]] = sommes.get(paiement["asset"], Decimal(0)) + Decimal(paiement["amount"] or 0)
    return " et ".join(f"{somme.normalize():f} {jeton}" for jeton, somme in sommes.items()) or "rien"


def ligne_de_bilan(bilan):
    achats = compter(len(bilan.achats), "achat") if bilan.achats else "aucun achat"
    return (f"Bilan : {compter(bilan.requetes, 'requête')} au modèle, {bilan.jetons_entree} jetons d'entrée et "
            f"{bilan.jetons_sortie} de sortie ; {achats}, {paye(bilan)} payé.")


def commande(arguments, options, racine=RACINE):
    """uv run kit agent "<mission>" : code 0 si l'agent a terminé sa mission."""
    mission = " ".join(arguments).strip()
    if not mission:
        print('Usage : uv run kit agent "<mission>", par exemple : '
              'uv run kit agent "Obtiens un proverbe du vendeur, à l\'adresse http://127.0.0.1:4021/proverbe"')
        return 1
    try:
        reglage = lire_reglages(racine)
    except Refus as refus:
        print(f"ÉCHEC : {refus}")
        return 1
    print(f"Mission confiée à l'agent, modèle {reglage.modele}, réseau {reglage.reseau.nom}")
    bilan = executer(mission, racine, "--detail" in options, dire=lambda texte: print(f"  {texte}"), avant=services)
    resultat = bilan.resultat
    if bilan.requetes:
        print("Réponse de l'agent :")
        for ligne in (bilan.taire(resultat["reponse"]).strip() or "(aucun texte)").splitlines():
            print(f"  {ligne}")
        print(ligne_de_bilan(bilan))
    if resultat["statut"] == "termine":
        return 0
    motif = bilan.taire(resultat["motif"])
    print(f"ÉCHEC : {'limite atteinte, ' if resultat['statut'] == 'limite' else ''}{motif}")
    return 1


def textes_livres(contenu):
    """Les textes d'un contenu livré : les valeurs texte d'un objet JSON, sinon le contenu entier."""
    try:
        valeur = json.loads(contenu)
    except ValueError:
        return [contenu]
    if isinstance(valeur, dict):
        return [v for v in valeur.values() if isinstance(v, str)] or [contenu]
    return [valeur] if isinstance(valeur, str) else [contenu]


def normal(texte):
    """Un texte comparable : sans casse, apostrophes et guillemets droits, espaces simples."""
    for courbes, droit in (("’‘´`", "'"), ("«»“”„", '"'), ("  ", " ")):
        for signe in courbes:
            texte = texte.replace(signe, droit)
    return " ".join(texte.casefold().split()).strip(" .!?\"'")


def figure(contenu, reponse):
    """Le contenu livré figure-t-il dans la réponse du modèle ?"""
    return all(normal(texte) in normal(reponse) for texte in textes_livres(contenu))
