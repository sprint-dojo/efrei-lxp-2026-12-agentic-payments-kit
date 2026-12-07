"""Les réseaux que le kit connaît : une liste fermée (SPEC § 5.2).

Deux noms y figurent : « local », le réseau de poche du kit, qui tient sur la
machine, et « base-sepolia », un réseau de test public. Tout autre nom est
refusé. Ajouter un réseau se décide dans SPEC.md, pas dans le code.

Chaque réseau se présente au protocole x402 comme une chaîne EVM, sous un
identifiant au format CAIP-2. L'identifiant du réseau et l'adresse du jeton
font partie des données signées : une autorisation signée pour un réseau ne
vaut sur aucun autre.

Les adresses des services auxquels le kit s'adresse, le facilitator et le
point d'accès au réseau, ne sont pas ici : ce sont des réglages, dans
equipe/reglages.toml. Ici, seulement ce qui s'affiche pour te guider.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Reseau:
    nom: str  # ce que l'on tape : --reseau local
    identifiant: str  # le nom que le protocole lui donne, au format CAIP-2
    jeton: str  # l'adresse du contrat du jeton
    nom_du_jeton: str  # le nom et la version signés dans le domaine EIP-712
    version_du_jeton: str
    symbole: str
    decimales: int
    explorateur: str = ""  # un explorateur public, où retrouver une transaction ; aucun sur le réseau local
    faucet: str = ""  # où doter un portefeuille ; sur le réseau local, uv run kit portefeuille doter

    def transaction(self, empreinte):
        """L'adresse d'une transaction sur l'explorateur ; vide sur le réseau local."""
        return f"{self.explorateur}/tx/{empreinte}" if self.explorateur and empreinte else ""


# 402402 : aucune chaîne publique ne porte cet identifiant (registre public
# des chaînes, ethereum-lists/chains sur GitHub, lu le 27 novembre 2026).
# Le jeton a six décimales, comme l'USDC. Son adresse est choisie pour se
# reconnaître ; aucun contrat n'y vit, le registre de la machine en tient lieu.
LOCAL = Reseau(
    nom="local",
    identifiant="eip155:402402",
    jeton="0x0000000000000000000000000000000000402402",
    nom_du_jeton="Jeton local",
    version_du_jeton="1",
    symbole="LOCAL",
    decimales=6,
)

# Base Sepolia, le réseau de test public de Base, et son USDC de test.
# L'identifiant, l'adresse du jeton, son nom et sa version signés sont ceux
# que la bibliothèque x402 connaît pour ce réseau, à la version du
# verrouillage (x402/mechanisms/evm/default_assets.py) : un test le vérifie.
# L'explorateur est celui de la documentation de Base (docs.base.org, page
# « Connecting to Base », lue le 7 décembre 2026) ; le faucet, celui de
# l'éditeur de l'USDC, que cite la même documentation (page « Network
# faucets », même date).
BASE_SEPOLIA = Reseau(
    nom="base-sepolia",
    identifiant="eip155:84532",
    jeton="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    nom_du_jeton="USDC",
    version_du_jeton="2",
    symbole="USDC",
    decimales=6,
    explorateur="https://sepolia.basescan.org",
    faucet="https://faucet.circle.com",
)

RESEAUX = {LOCAL.nom: LOCAL, BASE_SEPOLIA.nom: BASE_SEPOLIA}


class ReseauRefuse(ValueError):
    """Un nom de réseau hors de la liste du kit."""


def choisir(nom):
    """Le réseau de ce nom ; ReseauRefuse s'il n'est pas dans la liste."""
    if nom not in RESEAUX:
        raise ReseauRefuse(
            f"le réseau {nom!r} n'est pas dans la liste du kit, qui ne connaît que "
            f"{' et '.join(RESEAUX)}. Relance la commande avec --reseau local, qui marche sans connexion."
        )
    return RESEAUX[nom]


def declarer_jeton(reseau):
    """Inscrit le jeton du réseau dans la table des jetons que x402 connaît.

    Sans cela, la bibliothèque ne saurait pas convertir un prix en dollars
    vers le jeton du réseau local, et son client refuserait de payer dans un
    jeton inconnu. Inscrit, il est traité comme l'USDC d'un réseau de test,
    avec les mêmes garde-fous par défaut, dont le plafond par paiement : le
    kit n'en ajoute aucun et n'en retire aucun (SPEC § 5.4). L'USDC de test de
    base-sepolia y est déjà : setdefault n'y touche pas.
    """
    from x402.mechanisms.evm import DEFAULT_ASSETS

    DEFAULT_ASSETS.setdefault(reseau.identifiant, [{
        "asset": reseau.jeton,
        "name": reseau.nom_du_jeton,
        "version": reseau.version_du_jeton,
        "decimals": reseau.decimales,
        "symbol": reseau.symbole,
    }])
