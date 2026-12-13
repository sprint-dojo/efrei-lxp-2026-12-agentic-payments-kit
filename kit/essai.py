"""L'essai : `uv run kit essai`, la boucle entière d'une seule commande (SPEC § 5.5).

Il lance le facilitator de poche et le vendeur de l'équipe, chacun dans un
fil d'exécution de ce programme, sur un port libre de 127.0.0.1 ; il paie une
fois avec l'acheteur de l'équipe ; il vérifie le 402, le règlement, le 200,
et que les soldes ont bougé du prix ; il arrête ce qu'il a lancé. Rien ne
survit à la commande, et les ports sont rendus.

Sur le réseau de test, seul le vendeur tourne sur la machine : le règlement
passe par le facilitator public. L'essai demande d'abord au facilitator et
au point d'accès s'ils répondent ; après le paiement, il attend que la
transaction soit dans un bloc, puis que les soldes lus au point d'accès
aient bougé, au plus CONFIRMATION_S secondes.

Avec --agent, c'est l'agent de l'équipe qui achète, à la place de
l'acheteur : l'essai lui donne la mission d'obtenir un proverbe du vendeur,
puis vérifie qu'un paiement et un seul a été réglé, que le proverbe livré
figure dans la réponse de l'agent, et que les soldes ont bougé du prix
(SPEC § 5.7). Chaque requête au modèle se paie : le contrôle ne le joue pas.

Le contrôle joue le même essai, sur une copie du registre : il ne dépense
rien, et n'écrit pas de trace.
"""

import os
import shutil
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from kit import (RACINE, achat, chargeur, cle, facilitator, portefeuilles, registre, reglages, reseau_de_test, reseaux,
                 serveurs)

# Le plus long que l'essai attend, sur le réseau de test, que le règlement se
# voie au point d'accès. Base Sepolia produit plusieurs blocs par seconde
# (mesuré au point d'accès le 7 décembre 2026) : la marge est pour le point
# d'accès, qui peut avoir un temps de retard.
CONFIRMATION_S = 60

PLAFOND = ("le prix dépasse sans doute le plafond par paiement que la bibliothèque x402 pose par défaut, 1 dollar : "
           "baisse-le dans equipe/reglages.toml")
DOTER = "dote l'acheteur : uv run kit portefeuille doter acheteur 5 --reseau local"
DOTER_AU_FAUCET = (f"dote l'acheteur au faucet ; uv run kit portefeuille doter acheteur --reseau base-sepolia "
                   f"dit comment. {reseau_de_test.REPLI}")
HEURE = "vérifie que l'heure de cette machine est juste, puis relance"
LIRE_L_AGENT = "lis la réponse de l'agent ci-dessus, puis regarde equipe/agent.py : son invite, ses outils"

# La mission de l'essai --agent.
MISSION = "Obtiens un proverbe du vendeur, à l'adresse {url}, et cite-le mot pour mot dans ta réponse."

# Les raisons de refus du protocole, et ce qu'elles veulent dire ici.
CAUSES = {
    "invalid_exact_evm_insufficient_balance": ("solde insuffisant", DOTER),
    "invalid_exact_evm_nonce_already_used": ("autorisation déjà réglée", "relance : chaque paiement signe une autorisation neuve"),
    "invalid_exact_evm_payload_signature": ("signature refusée", "equipe/acheteur.py doit signer avec le portefeuille acheteur"),
    "invalid_exact_evm_payload_authorization_valid_before": ("autorisation expirée", HEURE),
    "invalid_exact_evm_payload_authorization_valid_after": ("autorisation pas encore valable", HEURE),
    # Le facilitator a simulé le transfert, et la simulation a échoué sans raison connue. Vu une fois sur
    # le réseau de test, le 7 décembre 2026 : relancé aussitôt, l'essai a réussi.
    "invalid_exact_evm_transaction_failed": ("le facilitator n'a pas pu simuler le transfert",
                                             "relance dans un instant ; si cela recommence, montre le résultat à l'animateur."),
}


class Echec(Exception):
    def __init__(self, cause, que_faire, detail=None):
        super().__init__(cause)
        self.cause, self.que_faire = cause, que_faire
        self.detail = detail  # ce que --detail montre en plus : une raison de refus entière


def route_payante(app):
    """La première route GET payante de l'application du vendeur, d'après son intergiciel x402."""
    for intergiciel in getattr(app, "user_middleware", []):
        routes = intergiciel.kwargs.get("routes")
        if routes is None:
            continue
        if not isinstance(routes, dict):
            return "/"  # une seule règle pour toutes les routes
        for motif in routes:
            methode, _, chemin = motif.partition(" ")
            if methode.upper() in ("GET", "*") and chemin:
                return chemin.replace("*", "essai")
    raise Echec("equipe/vendeur.py n'a aucune route GET payante.",
                "garde au moins une entrée « GET /… » dans son dictionnaire routes.")


def soldes(reglage):
    return {role: portefeuilles.solde(role, reglage.reseau, reglage.point_d_acces) for role in portefeuilles.ROLES}


def jouer(racine=RACINE, tracer=True, detail=False, dire=lambda *_: None, agent=False):
    """Joue l'essai. dire(bon, texte, que_faire) reçoit chaque étape. Lève Echec, avec la cause.

    agent : l'agent de l'équipe achète, à la place de l'acheteur.
    """
    reglage = reglages.lire(racine)
    reseau = reglage.reseau
    absents = [role for role in portefeuilles.ROLES if not portefeuilles.existe(role)]
    if absents:
        raise Echec(f"le portefeuille {absents[0]} n'existe pas.", f"lance uv run kit portefeuille creer {absents[0]}")
    if agent and not cle.lire():
        raise Echec("aucune clé du modèle sur cette machine, et l'agent en a besoin.", "enregistre-la : uv run kit cle")
    if reseau is not reseaux.LOCAL:
        reseau_de_test.declare(reglage.facilitator, reseau)
        dire(True, f"facilitator {reglage.facilitator} : répond et déclare {reseau.nom}", None)
        reseau_de_test.verifier(reglage.point_d_acces, reseau)
        dire(True, f"point d'accès {reglage.point_d_acces} : répond et sert {reseau.nom}", None)
    with ExitStack() as pile:
        if reseau is reseaux.LOCAL:
            poche = pile.enter_context(serveurs.EnFond(facilitator.application(reseau), detail=detail))
            reglages.choisir_facilitator(poche.url)
            pile.callback(reglages.choisir_facilitator, None)
            dire(True, f"facilitator de poche lancé sur {poche.url}", None)
        try:
            app = chargeur.charger("vendeur", racine).app
        except chargeur.ChargementImpossible as panne:
            raise Echec(str(panne), "corrige equipe/vendeur.py, ou reprends celui du kit.") from panne
        chemin = route_payante(app)
        vendeur = pile.enter_context(serveurs.EnFond(app, detail=detail))
        dire(True, f"vendeur lancé sur {vendeur.url}", None)
        avant = soldes(reglage)
        if reseau is not reseaux.LOCAL:
            dire(True, "soldes avant : " + ", ".join(f"{role} {avant[role]}" for role in avant) + f" {reseau.symbole}", None)
        if agent:
            achete, reponse = faire_acheter_l_agent(vendeur.url + chemin, racine, detail, dire)
            resultat, evenements, ecoute = achete
        else:
            resultat, evenements, ecoute = achat.acheter(vendeur.url + chemin, racine, tracer=tracer, detail=detail)
    juger(evenements, resultat, ecoute, avant, reglage, chemin, dire, detail)
    if agent:
        from kit import mission

        if not mission.figure(resultat["contenu"], reponse):
            raise Echec("le proverbe livré ne figure pas dans la réponse de l'agent.", LIRE_L_AGENT)
        dire(True, "un paiement et un seul réglé ; le proverbe livré figure dans la réponse de l'agent", None)


def faire_acheter_l_agent(url, racine, detail, dire):
    """Donne la mission à l'agent ; rend ((résultat, événements, écoute) de son achat, sa réponse). Echec sinon.

    L'achat rendu est le seul que le facilitator a réglé ; si l'agent n'en a
    fait régler aucun, son dernier achat, dont juger() dira la cause.
    """
    from kit import mission

    bilan = mission.executer(MISSION.format(url=url), racine, detail, dire=lambda texte: dire(None, texte, None))
    resultat, reponse = bilan.resultat, bilan.taire(bilan.resultat["reponse"])
    if bilan.requetes:
        dire(None, "réponse de l'agent : " + mission.une_ligne(reponse or "(aucun texte)", 400), None)
        dire(None, mission.ligne_de_bilan(bilan).replace("Bilan", "bilan", 1), None)
    if resultat["statut"] != "termine":
        if resultat["motif"] == mission.CAGNOTTE:
            que_faire = None  # le message de la cagnotte dit déjà quoi faire
        elif resultat["statut"] == "erreur":
            que_faire = "relance avec --detail pour en savoir plus."
        else:
            que_faire = LIRE_L_AGENT
        raise Echec(f"l'agent n'a pas fini sa mission : {bilan.taire(resultat['motif'])}", que_faire)
    payes = bilan.payes()
    if len(payes) > 1:
        raise Echec(f"l'agent a fait régler {len(payes)} paiements, au lieu d'un seul.", LIRE_L_AGENT)
    if not payes and not bilan.achats:
        raise Echec("l'agent n'a rien acheté.", LIRE_L_AGENT)
    return (payes or bilan.achats)[-1], reponse


def confirmer(reglage, transaction, avant, attendu, dire):
    """Sur le réseau de test : attend la transaction dans un bloc, puis les soldes ; rend les soldes d'après."""
    reseau, fin = reglage.reseau, time.monotonic() + CONFIRMATION_S
    lien = reseau.transaction(transaction)
    recu = reseau_de_test.attendre(lambda: reseau_de_test.recu(reglage.point_d_acces, transaction), CONFIRMATION_S)
    if recu is None:
        raise Echec(f"la transaction n'est pas dans un bloc après {CONFIRMATION_S} secondes ; elle est peut-être encore en attente.",
                    f"regarde-la sur l'explorateur, {lien}, puis lis les soldes : uv run kit portefeuille solde acheteur --reseau {reseau.nom}")
    if recu.get("status") != "0x1":
        raise Echec("la transaction est dans un bloc, mais elle a échoué : rien n'a été transféré.",
                    f"regarde-la sur l'explorateur, {lien}, et montre-la à l'animateur.")
    dire(True, f"confirmée dans le bloc {int(recu['blockNumber'], 16)}", None)

    def bouges():
        apres = soldes(reglage)
        return apres if ecarts(avant, apres, reseau) == attendu else None

    apres = reseau_de_test.attendre(bouges, max(fin - time.monotonic(), 0))
    return apres or soldes(reglage)


def ecarts(avant, apres, reseau):
    return {role: registre.en_unites(apres[role], reseau.decimales) - registre.en_unites(avant[role], reseau.decimales)
            for role in avant}


def juger(evenements, resultat, ecoute, avant, reglage, chemin, dire, detail=False):
    """Lit les événements de l'appel, étape par étape, et lève Echec à la première qui manque."""
    reseau = reglage.reseau
    par_nom = {e["event"]: e for e in evenements}
    demande, paiement, livraison = par_nom.get("request"), par_nom.get("payment"), par_nom.get("delivery")
    motif = ecoute.taire(resultat["motif"])
    if resultat["statut"] == "erreur" and (demande is None or demande["http_status"] != 402):
        raise Echec(motif or "l'acheteur n'a pas pu appeler le vendeur.", "relance avec --detail pour en savoir plus.")
    if demande["http_status"] != 402:
        raise Echec(f"GET {chemin} a répondu {demande['http_status']} au lieu de 402 : la route n'est pas payante.",
                    "regarde le dictionnaire routes de equipe/vendeur.py.")
    dire(True, f"402 : GET {chemin} coûte {demande['amount']} {demande['asset']}, à payer à {demande['payee']}", None)
    if paiement is None:
        raise Echec(motif or "l'acheteur n'a rien payé.", PLAFOND)
    if paiement["payment_status"] != "success":
        code = paiement["payment_status"]
        if code in CAUSES:
            cause, que_faire = CAUSES[code]
            if que_faire == DOTER and reseau is not reseaux.LOCAL:
                que_faire = DOTER_AU_FAUCET
            raise Echec(f"{cause} ({code})", que_faire)
        if not code:
            raise Echec("paiement refusé, sans raison donnée.", "relance avec --detail, et montre le résultat à l'animateur.")
        # Une raison que le kit ne connaît pas peut faire des lignes : en quelques mots, entière avec --detail.
        court = achat.raison_courte(code)
        raise Echec(f"paiement refusé, pour une raison que le kit ne connaît pas : {court}.",
                    "relance avec --detail, et montre le résultat à l'animateur." if not detail or court == code.strip()
                    else "montre la raison entière, ci-dessous, à l'animateur.", detail=code if detail else None)
    dire(True, f"paiement signé par l'acheteur {paiement['payer']}, présenté au vendeur", None)
    dire(True, f"règlement : transaction {paiement['tx_hash']}", None)
    if reseau.explorateur:
        dire(True, f"sur l'explorateur : {reseau.transaction(paiement['tx_hash'])}", None)
    if livraison["delivery"] != "delivered":
        raise Echec(f"réglé, mais rien n'est livré ({livraison['http_status']}) : {motif}",
                    "regarde la route payante de equipe/vendeur.py, ou relance avec --detail.")
    dire(True, f"{livraison['http_status']} : livré, {ecoute.taire(resultat['contenu'])[:80]}", None)
    prix = registre.en_unites(demande["amount"], reseau.decimales)
    attendu = {"acheteur": -prix, "vendeur": prix}
    if reseau is reseaux.LOCAL:
        apres = soldes(reglage)
    else:
        apres = confirmer(reglage, paiement["tx_hash"], avant, attendu, dire)
    texte = ", ".join(f"{role} {avant[role]} → {apres[role]}" for role in avant) + f" {reseau.symbole}"
    if ecarts(avant, apres, reseau) != attendu and reseau is not reseaux.LOCAL:
        raise Echec(f"la transaction est confirmée, mais les soldes lus au point d'accès n'ont pas bougé du prix "
                    f"en {CONFIRMATION_S} secondes : {texte}.",
                    f"le point d'accès est peut-être en retard : relis-les dans une minute, uv run kit portefeuille solde acheteur --reseau {reseau.nom}")
    if ecarts(avant, apres, reseau) != attendu:
        raise Echec(f"les soldes n'ont pas bougé du prix : {texte}.", "relance avec --detail, et montre le résultat à l'animateur.")
    dire(True, f"soldes : {texte}", None)


def afficher(bon, texte, que_faire):
    """Une étape : OK, ÉCHEC, ou rien pour une ligne qui renseigne (bon vaut None)."""
    print(f"  {'     ' if bon is None else 'OK   ' if bon else 'ÉCHEC'}  {texte}")
    if que_faire:
        print(f"         Que faire : {que_faire}")


def commande(arguments, options):
    """uv run kit essai : RÉUSSITE (code 0) ou ÉCHEC (code 1), avec la cause."""
    try:
        reseau = reglages.lire().reseau
    except (reseaux.ReseauRefuse, reglages.ReglagesIllisibles) as refus:
        print(f"ÉCHEC : {refus}")
        return 1
    agent = "--agent" in options
    par = " par l'agent" if agent else ""
    print(f"Essai de la boucle de paiement{par}, sur le réseau {reseau.nom}")
    try:
        jouer(detail="--detail" in options, dire=afficher, agent=agent)
    except (Echec, reseau_de_test.Injoignable, serveurs.PortPris, registre.RegistreIllisible) as echec:
        cause = getattr(echec, "cause", str(echec))
        afficher(False, cause, getattr(echec, "que_faire", None))
        if getattr(echec, "detail", None):
            print(f"         Raison entière : {echec.detail}")
        print(f"ÉCHEC : {cause}")
        return 1
    print("RÉUSSITE")
    return 0


def controler(racine=RACINE):
    """La ligne du contrôle : l'essai sur le réseau local réussit, joué sur une copie du registre (SPEC § 4)."""
    with tempfile.TemporaryDirectory() as dossier:
        if registre.fichier().is_file():
            shutil.copy2(registre.fichier(), Path(dossier) / "registre.json")
        avant_env, avant_reseau = os.environ.get(registre.VARIABLE), reglages._reseau_choisi
        os.environ[registre.VARIABLE] = dossier
        reglages.choisir_reseau("local")
        try:
            jouer(racine, tracer=False)
        except (Echec, serveurs.PortPris, registre.RegistreIllisible) as echec:
            return False, f"essai sur le réseau local : {getattr(echec, 'cause', echec)}", getattr(
                echec, "que_faire", "relance uv run kit essai, et lis la cause.")
        finally:
            reglages._reseau_choisi = avant_reseau
            if avant_env is None:
                os.environ.pop(registre.VARIABLE, None)
            else:
                os.environ[registre.VARIABLE] = avant_env
    return True, "essai sur le réseau local : 402, paiement réglé, 200, soldes justes (sur une copie du registre)", None
