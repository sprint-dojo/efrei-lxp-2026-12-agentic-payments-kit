"""L'agent de l'équipe : agir(mission) confie une mission à un modèle de langage muni de deux outils.

Un agent, ici, c'est une boucle. Le modèle lit la mission et répond : par du
texte, ou en demandant un outil. Ce code exécute l'outil et rend le résultat
au modèle, qui répond de nouveau ; et ainsi de suite, jusqu'à ce qu'il
réponde sans rien demander. Le modèle n'exécute rien lui-même : il demande.

uv run kit agent "<mission>" appelle agir(), qui rend les quatre champs que le
kit connaît : statut (termine, limite ou erreur), reponse, achats, motif. Le
modèle et les deux bornes, tours_max et jetons_de_sortie_max, se règlent dans
reglages.toml, rubrique [agent] : chaque requête au modèle se paie.
"""

import json

import httpx
from kit import achat, journal, modele, reglages
from x402.http.utils import decode_payment_required_header

INVITE = """Tu es l'agent d'une équipe : tu obtiens pour elle des ressources sur le web, gratuites ou payantes.
Tu as deux outils. consulter regarde une ressource sans jamais payer. payer l'obtient, et la paie si elle est payante.
Quand ta mission est faite, ou qu'elle ne peut pas l'être, réponds sans outil, en français : dis ce que tu as obtenu, en le citant, et ce que tu as dépensé.
Ta réponse finale s'écrit en texte simple, sans mise en forme."""

URL = {"type": "object", "properties": {"url": {"type": "string", "description": "l'adresse de la ressource"}}, "required": ["url"]}
OUTILS = [  # ce que le modèle sait de chaque outil : son nom, à quoi il sert, ce qu'il attend
    {"name": "consulter", "input_schema": URL, "description": "Demande une ressource sans jamais payer. Rend son code HTTP ; "
     "son contenu si elle est gratuite ; si elle est payante (code 402), le prix, le jeton, le réseau et le destinataire."},
    {"name": "payer", "input_schema": URL, "description": "Demande une ressource et la paie si elle est payante. Rend le statut "
     "(paye, gratuit, refuse ou erreur), le contenu livré, le montant payé et, en cas d'échec, le motif."},
]


def agir(mission):
    reglage = reglages.lire()
    client = modele.client()  # la bibliothèque du fournisseur, avec la clé que uv run kit cle a rangée
    messages, achats, texte = [{"role": "user", "content": mission}], [], ""
    for tour in range(1, reglage.tours_max + 1):
        reponse = client.messages.create(model=reglage.modele, max_tokens=reglage.jetons_de_sortie_max,
                                         system=INVITE, tools=OUTILS, messages=messages)
        texte = "".join(bloc.text for bloc in reponse.content if bloc.type == "text") or texte
        if reponse.stop_reason == "max_tokens":  # coupée : un outil demandé à moitié ne s'exécute pas
            return resultat("limite", texte, achats, f"réponse du modèle coupée à {reglage.jetons_de_sortie_max} jetons, "
                            "sa réflexion comprise : relève jetons_de_sortie_max dans equipe/reglages.toml")
        if reponse.stop_reason != "tool_use":
            return resultat("termine", texte, achats)  # le modèle répond sans rien demander : la mission est finie
        if tour == reglage.tours_max:
            break  # il demande encore un outil, mais il ne pourrait plus en lire le résultat
        messages.append({"role": "assistant", "content": reponse.content})  # tel quel, réflexion comprise
        messages.append({"role": "user", "content": [executer(demande, achats) for demande in reponse.content
                                                     if demande.type == "tool_use"]})
    return resultat("limite", texte, achats, f"{reglage.tours_max} tours sans réponse finale (tours_max)")


def executer(demande, achats):
    """Exécute l'outil que le modèle demande ; rend le bloc tool_result qui lui répond."""
    url = str(demande.input.get("url", ""))
    try:
        if demande.name == "consulter":
            sortie = consulter(url)
        elif demande.name == "payer":
            achats.append(achat.par_l_agent(url))  # payer(url) de acheteur.py ; le kit en écrit la trace
            paye = achats[-1]
            sortie = {"statut": paye["statut"], "contenu": paye["contenu"], "montant_paye": achat.montant(paye["recu"]),
                      "motif": paye["motif"]}  # sans le reçu complet
        else:
            raise ValueError(f"l'outil {demande.name} n'existe pas ; les outils sont consulter et payer")
    except Exception as erreur:  # le modèle lit l'erreur, et peut s'y prendre autrement
        return {"type": "tool_result", "tool_use_id": demande.id, "content": str(erreur), "is_error": True}
    return {"type": "tool_result", "tool_use_id": demande.id, "content": json.dumps(sortie, ensure_ascii=False)}


def consulter(url):
    reponse = httpx.get(url, timeout=30)  # une simple demande, sans autorisation de paiement : rien ne peut partir
    if reponse.status_code != 402:
        return {"code": reponse.status_code, "contenu": reponse.text if reponse.is_success else ""}
    attendu = decode_payment_required_header(reponse.headers["payment-required"]).accepts[0]  # ce que le vendeur attend
    jeton, prix = journal.lisible(attendu.model_dump(by_alias=True))
    return {"code": 402, "prix": prix, "jeton": jeton, "reseau": attendu.network, "destinataire": attendu.pay_to}


def resultat(statut, reponse="", achats=(), motif=""):
    return {"statut": statut, "reponse": reponse, "achats": list(achats), "motif": motif}
