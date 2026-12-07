"""Le modèle de langage de l'agent : le client du fournisseur, et ce que le kit en relève.

equipe/agent.py obtient son client par client(). La clé est lue par
kit/cle.py, dans le dossier personnel, et ne sert qu'à l'en-tête des
requêtes au fournisseur : le kit ne la met dans aucune variable
d'environnement. L'adresse du fournisseur est écrite ici, en dur : aucun
réglage ni aucune variable ne peut envoyer la clé ailleurs.

Chaque requête au modèle se paie. Le client porte un intergiciel du kit,
relever(), que la bibliothèque du fournisseur appelle à chaque requête. Le
temps d'une mission (with ecouter() as ecoute), il note pour chaque requête
sa durée, les jetons d'entrée et de sortie que le fournisseur compte, les
outils que le modèle demande, et le statut de ce que l'agent lui rend. Le
kit en tire le bilan et la trace d'agent (SPEC § 7.6). Il ne note ni la clé,
ni l'invite, ni le texte des messages.
"""

import json
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

from kit import cle

# L'adresse du fournisseur, celle de sa bibliothèque par défaut.
ADRESSE = "https://api.anthropic.com"

# Le plus long qu'on attend une réponse du modèle, pour une requête : une
# réponse de 1 000 jetons vient en quelques secondes.
DELAI_S = 60


class CleAbsente(Exception):
    """Aucune clé du modèle sur cette machine."""


def client():
    """Le client de la bibliothèque du fournisseur, avec la clé de la machine et l'intergiciel du kit."""
    import anthropic

    valeur = cle.lire()
    if not valeur:
        raise CleAbsente("aucune clé du modèle sur cette machine, et l'agent en a besoin. Enregistre-la : uv run kit cle")
    # base_url donné en clair : la bibliothèque ne consulte alors aucune variable d'environnement pour l'adresse.
    return anthropic.Anthropic(api_key=valeur, base_url=ADRESSE, timeout=DELAI_S, middleware=[relever])


# --- Ce que le kit relève ---------------------------------------------------------


def champ(bloc, nom):
    """Un champ d'un bloc de message : un dictionnaire, ou un objet de la bibliothèque."""
    return bloc.get(nom) if isinstance(bloc, dict) else getattr(bloc, nom, None)


def texte_rendu(bloc):
    """Le texte d'un résultat d'outil : une chaîne, ou une liste de blocs de texte."""
    contenu = champ(bloc, "content")
    if isinstance(contenu, str):
        return contenu
    return " ".join(str(champ(morceau, "text") or "") for morceau in contenu or [])


def statut_rendu(bloc, texte):
    """Le statut que l'outil a rendu au modèle : son champ statut ou code, sinon erreur s'il a échoué."""
    try:
        valeur = json.loads(texte)
    except ValueError:
        valeur = None
    if isinstance(valeur, dict) and (valeur.get("statut") is not None or valeur.get("code") is not None):
        return str(valeur.get("statut") if valeur.get("statut") is not None else valeur.get("code"))
    return "erreur" if champ(bloc, "is_error") else ""


@dataclass
class Ecoute:
    """Ce que le kit relève des requêtes au modèle, le temps d'une mission."""

    dire: object  # dire(outil, texte) : appelé quand le résultat d'un outil part au modèle
    requetes: int = 0  # toutes les requêtes envoyées, même celles qui échouent
    tours: list = field(default_factory=list)  # une entrée par réponse du modèle
    attente: dict = field(default_factory=dict)  # les outils demandés, dont le résultat n'est pas encore rendu

    @property
    def jetons_entree(self):
        return sum(tour["jetons_entree"] for tour in self.tours)

    @property
    def jetons_sortie(self):
        return sum(tour["jetons_sortie"] for tour in self.tours)

    def rendre(self, corps):
        """Les résultats d'outils que porte une requête, rapprochés des outils que le modèle a demandés."""
        messages = (corps or {}).get("messages") or []
        if not messages or champ(messages[-1], "role") != "user" or isinstance(champ(messages[-1], "content"), str):
            return
        for bloc in champ(messages[-1], "content") or []:
            outil = self.attente.pop(champ(bloc, "tool_use_id"), None) if champ(bloc, "type") == "tool_result" else None
            if outil is not None:
                texte = texte_rendu(bloc)
                outil["statut"] = statut_rendu(bloc, texte)
                self.dire(outil, texte)

    def noter(self, corps, duree_s):
        """Une réponse du modèle : les outils qu'il demande, les jetons comptés, la durée."""
        usage = corps.get("usage") or {}
        tour = {"outils": [], "jetons_entree": int(usage.get("input_tokens") or 0),
                "jetons_sortie": int(usage.get("output_tokens") or 0), "duree_s": round(duree_s, 2)}
        for bloc in corps.get("content") or []:
            if bloc.get("type") == "tool_use":
                entree = bloc.get("input") if isinstance(bloc.get("input"), dict) else {}
                outil = {"nom": str(bloc.get("name", "")), "adresse": str(entree.get("url", "")), "statut": ""}
                tour["outils"].append(outil)
                self.attente[bloc.get("id")] = outil
        self.tours.append(tour)


_ecoute = None  # l'écoute de la mission en cours ; None hors d'une mission


def relever(demande, suite):
    """L'intergiciel du kit : la bibliothèque l'appelle à chaque requête au modèle, nouvel essai compris."""
    ecoute = _ecoute
    if ecoute is None:
        return suite(demande)
    ecoute.requetes += 1
    ecoute.rendre(demande.json if isinstance(demande.json, dict) else None)
    chrono = time.monotonic()
    reponse = suite(demande)
    if reponse.status_code == 200:
        try:
            ecoute.noter(reponse.json(), time.monotonic() - chrono)
        except (ValueError, AttributeError, TypeError):
            pass  # une réponse que le kit ne sait pas lire : la bibliothèque dira ce qui ne va pas
    return reponse


@contextmanager
def ecouter(dire=lambda outil, texte: None):
    """with ecouter() as ecoute : … ; ecoute relève chaque requête au modèle faite dans le bloc."""
    global _ecoute
    _ecoute = Ecoute(dire=dire)
    try:
        yield _ecoute
    finally:
        _ecoute = None
