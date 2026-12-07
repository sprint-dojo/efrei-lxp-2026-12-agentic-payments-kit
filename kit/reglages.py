"""Les réglages de l'équipe : equipe/reglages.toml.

Le kit les lit à chaque commande ; en changer ne demande aucune ligne de code
(SPEC § 5.2). Le réseau est celui de reglages.toml, sauf si une commande en
choisit un autre par --reseau : le kit le note ici, par choisir_reseau(), et
le vendeur comme l'acheteur le lisent par lire(). L'essai, qui lance son
propre facilitator sur un port libre, en note de même l'adresse.

Les adresses des services se règlent réseau par réseau, dans la rubrique
[reseaux.<nom>] : le facilitator, et pour le réseau de test le point d'accès
qui sert à lire un solde ou une transaction.

La rubrique [agent] règle l'agent de l'équipe (SPEC § 5.7) : le modèle, et
les deux bornes qui protègent la cagnotte, le nombre de tours et le nombre de
jetons de sortie par requête. Seules les commandes de l'agent s'en servent :
une rubrique absente ou fausse ne gêne pas les autres (agent_valide).

Lire les réglages inscrit aussi le jeton du réseau auprès de la bibliothèque
x402 (reseaux.declarer_jeton) : le vendeur peut alors fixer son prix en dollars.
"""

import tomllib
from dataclasses import dataclass

from kit import RACINE, reseaux

_reseau_choisi = None
_facilitator_choisi = None


class ReglagesIllisibles(ValueError):
    """Un fichier de réglages absent, mal formé, ou un réglage manquant."""


@dataclass(frozen=True)
class Reglages:
    reseau: reseaux.Reseau
    facilitator: str  # l'adresse du facilitator du réseau choisi
    point_d_acces: str | None  # l'adresse du point d'accès du réseau choisi ; None sur le réseau local
    prix: str | None  # le prix de la route payante du vendeur
    port_vendeur: int | None
    modele: object = None  # [agent] : le modèle de l'agent, puis ses deux bornes
    tours_max: object = None
    jetons_de_sortie_max: object = None


def choisir_reseau(nom):
    """Le réseau de --reseau, pour toute la commande. ReseauRefuse s'il est hors liste."""
    global _reseau_choisi
    _reseau_choisi = reseaux.choisir(nom) if nom else None


def choisir_facilitator(url):
    """L'adresse du facilitator que l'essai vient de lancer ; None : celle de reglages.toml."""
    global _facilitator_choisi
    _facilitator_choisi = url


def lire(racine=RACINE):
    chemin = racine / "equipe" / "reglages.toml"
    try:
        texte = tomllib.loads(chemin.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ReglagesIllisibles(f"{chemin.name} est absent du dossier equipe/. Récupère-le : git checkout -- equipe/reglages.toml") from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as erreur:
        raise ReglagesIllisibles(f"equipe/reglages.toml ne se lit pas ({erreur}). Corrige la ligne indiquée.") from None
    try:
        reseau = _reseau_choisi or reseaux.choisir(texte.get("reseau", ""))
    except reseaux.ReseauRefuse:
        raise reseaux.ReseauRefuse(
            f"equipe/reglages.toml choisit le réseau {texte.get('reseau')!r}, qui n'est pas dans la liste du kit "
            f"({' et '.join(reseaux.RESEAUX)}). Écris-y : reseau = \"local\""
        ) from None
    reseaux.declarer_jeton(reseau)
    rubrique = texte.get("reseaux")
    services = rubrique.get(reseau.nom) if isinstance(rubrique, dict) else None
    facilitator = _facilitator_choisi or adresse(services, "facilitator", reseau)
    point_d_acces = None if reseau is reseaux.LOCAL else adresse(services, "point_d_acces", reseau)
    vendeur = texte.get("vendeur", {})
    agent = texte.get("agent") if isinstance(texte.get("agent"), dict) else {}
    return Reglages(reseau=reseau, facilitator=facilitator, point_d_acces=point_d_acces,
                    prix=vendeur.get("prix"), port_vendeur=vendeur.get("port"), modele=agent.get("modele"),
                    tours_max=agent.get("tours_max"), jetons_de_sortie_max=agent.get("jetons_de_sortie_max"))


def agent_valide(reglage):
    """Les réglages de l'agent ont la bonne forme ; ReglagesIllisibles sinon, avec quoi écrire."""
    que_faire = "Écris-le dans la rubrique [agent] de equipe/reglages.toml, ou reprends le fichier du kit : git checkout -- equipe/reglages.toml"
    if not isinstance(reglage.modele, str) or not reglage.modele.strip():
        raise ReglagesIllisibles(f"equipe/reglages.toml ne donne pas le modèle de l'agent, modele = \"…\". {que_faire}")
    for nom in ("tours_max", "jetons_de_sortie_max"):
        valeur = getattr(reglage, nom)
        if isinstance(valeur, bool) or not isinstance(valeur, int) or valeur < 1:
            raise ReglagesIllisibles(f"equipe/reglages.toml ne donne pas {nom}, un nombre entier au moins égal à 1. {que_faire}")


def adresse(services, nom, reseau):
    """L'adresse d'un service de la rubrique [reseaux.<nom du réseau>] ; ReglagesIllisibles si elle manque."""
    valeur = services.get(nom) if isinstance(services, dict) else None
    if not isinstance(valeur, str) or not valeur.strip():
        raise ReglagesIllisibles(
            f"equipe/reglages.toml ne donne pas l'adresse {nom} du réseau {reseau.nom}. Ajoute-la dans sa "
            f"rubrique [reseaux.{reseau.nom}], ou reprends le fichier du kit : git checkout -- equipe/reglages.toml"
        )
    return valeur.strip().rstrip("/")
