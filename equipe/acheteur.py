"""L'acheteur de l'équipe : payer(url) demande une ressource, et la paie si elle est payante.

Le geste du protocole x402 : demander ; recevoir le 402, qui dit ce que le
vendeur attend ; signer une autorisation avec le portefeuille acheteur ;
redemander, l'autorisation jointe. uv run kit payer <url> appelle payer(),
qui rend les quatre champs que le kit connaît : statut (paye, gratuit, refuse
ou erreur), contenu, recu, motif.
"""

import secrets

import httpx
from kit import portefeuilles, reglages
from x402 import x402ClientSync
from x402.http import x402HTTPClientSync
from x402.mechanisms.evm import EthAccountSigner
from x402.mechanisms.evm.exact import register_exact_evm_client
from x402.schemas import PaymentError


def payer(url):
    appel = {"X-Call-Id": secrets.token_hex(8)}  # le vendeur le reçoit aussi : il relie les deux côtés d'un achat
    client = x402ClientSync()  # avec les garde-fous de x402 par défaut : un jeton connu, 1 dollar au plus
    signataire = EthAccountSigner(portefeuilles.compte("acheteur"))
    register_exact_evm_client(client, signataire, networks=reglages.lire().reseau.identifiant)
    protocole = x402HTTPClientSync(client)
    with httpx.Client(timeout=30) as http:
        reponse = http.get(url, headers=appel)
        if reponse.status_code != 402:
            return resultat("gratuit", reponse.text) if reponse.is_success else en_panne(reponse)
        try:
            autorisation, paiement = protocole.handle_402_response(dict(reponse.headers), reponse.content, url)
        except PaymentError as refus:  # un garde-fou a dit non : rien n'est signé
            return resultat("refuse", motif=f"l'acheteur refuse de payer : {refus}")
        reponse = http.get(url, headers={**appel, **autorisation})
    reglement = lire(protocole.get_payment_settle_response, reponse)  # ce que le facilitator a réglé, s'il l'a dit
    exigence = paiement.accepted  # ce que l'acheteur a accepté de payer, en plus petites unités du jeton
    recu = {"montant": exigence.amount, "jeton": exigence.asset, "reseau": exigence.network, "destinataire": exigence.pay_to,
            "paiement": paiement.payload["authorization"]["nonce"], "transaction": getattr(reglement, "transaction", "")}
    if reponse.is_success:
        return resultat("paye", reponse.text, recu)
    if getattr(reglement, "success", False):  # l'argent est parti, rien n'est arrivé : le reçu le prouve
        return resultat("erreur", recu=recu, motif=f"payé, mais rien n'a été livré : le vendeur a répondu {reponse.status_code}")
    if reponse.status_code != 402:  # refuse est réservé au paiement que l'acheteur ou le facilitator refuse
        return en_panne(reponse)
    for dit in (reglement, lire(protocole.get_payment_required_response, reponse)):  # la raison du refus
        if getattr(dit, "error_reason", None) or getattr(dit, "error", None):
            return resultat("refuse", motif=getattr(dit, "error_reason", None) or dit.error)
    return resultat("refuse", motif="le facilitator a refusé le paiement, sans dire pourquoi")


def resultat(statut, contenu="", recu=None, motif=""):
    return {"statut": statut, "contenu": contenu, "recu": recu or {}, "motif": motif}


def en_panne(reponse):
    return resultat("erreur", motif=f"le vendeur a répondu {reponse.status_code}, rien n'a été payé")


def lire(en_tete, reponse):
    """Un en-tête du protocole, décodé ; None s'il n'y est pas."""
    try:
        return en_tete(reponse.headers.get)
    except ValueError:
        return None
