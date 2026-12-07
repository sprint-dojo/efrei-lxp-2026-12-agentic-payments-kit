"""Le chemin du réseau de test, joué contre des doubles sur 127.0.0.1 : aucun service tiers n'est touché.

Deux doubles tiennent lieu des services publics :
- le facilitator : celui de poche, servi pour base-sepolia, qui vérifie la
  signature avec le domaine de l'USDC de test et règle au registre du test.
  Comme le facilitator public, il recopie la signature dans le message libre
  de ses refus ;
- le point d'accès : il répond en JSON-RPC, d'après le même registre.

Les commandes tournent dans une copie du kit, sous un garde-réseau posé dans
le programme lancé lui-même : toute connexion hors de la machine, et toute
résolution d'un nom autre que la machine, y échouent.

Ce que ces tests ne prouvent pas : que les services publics répondent comme
les doubles, ni que le domaine signé est celui du vrai contrat. Le lot 1b le
prouve à la main, sur le réseau de test.
"""

import json
import re
import socket
import subprocess
import sys

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from kit import controle, facilitator, portefeuilles, registre, reseau_de_test, serveurs
from kit.reseaux import BASE_SEPOLIA, LOCAL

from conftest import LANCEUR, copier_kit, refuser_le_reseau

# Le garde-réseau, dans le programme lancé : conftest.py ne garde que celui des tests.
GARDE = """
import ipaddress, socket
_connecter, _resoudre = socket.socket.connect, socket.getaddrinfo
def _locale(adresse):
    try:
        return ipaddress.ip_address(adresse).is_loopback
    except ValueError:
        return adresse == "localhost"
def _garder(prise, adresse, *reste):
    if isinstance(adresse, tuple) and not _locale(adresse[0]):
        raise RuntimeError(f"connexion hors de la machine : {adresse!r}")
    return _connecter(prise, adresse, *reste)
def _resoudre_garde(hote, *reste, **options):
    if hote is not None and not _locale(hote.decode() if isinstance(hote, bytes) else hote):
        raise RuntimeError(f"nom hors de la machine : {hote!r}")
    return _resoudre(hote, *reste, **options)
socket.socket.connect, socket.getaddrinfo = _garder, _resoudre_garde
"""


def lancer_garde(dossier, *arguments):
    resultat = subprocess.run([sys.executable, "-c", GARDE + LANCEUR.replace("; ", "\n"), *arguments],
                              cwd=dossier, capture_output=True, stdin=subprocess.DEVNULL)
    return resultat.returncode, resultat.stdout.decode("utf-8") + resultat.stderr.decode("utf-8")


# --- Les doubles ----------------------------------------------------------------


def facilitator_public(signatures, reglement_brut=False):
    """Le facilitator de poche, servi pour base-sepolia ; ses refus recopient la signature, comme le public.

    reglement_brut : il refuse tout règlement par un code 400, la signature dans
    le corps. La bibliothèque x402 recopie alors ce corps dans l'en-tête
    PAYMENT-RESPONSE que le vendeur renvoie à l'acheteur.
    """
    app = facilitator.application(BASE_SEPOLIA)

    @app.middleware("http")
    async def recopier_la_signature(requete, suite):
        if requete.url.path not in ("/verify", "/settle"):
            return await suite(requete)
        demande = await requete.body()
        signature = json.loads(demande)["paymentPayload"]["payload"]["signature"]
        signatures.append(signature)
        if reglement_brut and requete.url.path == "/settle":
            return JSONResponse({"error": f"refusé, signature {signature}"}, status_code=400)
        reponse = await suite(requete)
        corps = json.loads(b"".join([morceau async for morceau in reponse.body_iterator]))
        if corps.get("isValid") is False:
            corps["invalidMessage"] = f"refusé, signature {signature}"
        if corps.get("success") is False:
            corps["errorMessage"] = f"refusé, signature {signature}"
        return JSONResponse(corps)

    return app


def point_d_acces(chaine=BASE_SEPOLIA.identifiant):
    """Le point d'accès au réseau de test, en JSON-RPC, d'après le registre du test."""
    app = FastAPI()

    @app.post("/")
    def repondre(demande: dict):
        methode, parametres = demande["method"], demande.get("params", [])
        etat = registre.lire(BASE_SEPOLIA)
        if methode == "eth_chainId":
            resultat = hex(int(chaine.split(":")[1]))
        elif methode == "eth_call":
            appel = parametres[0]
            assert appel["to"] == BASE_SEPOLIA.jeton and appel["data"].startswith(reseau_de_test.BALANCE_OF)
            resultat = hex(registre.solde(etat, "0x" + appel["data"][-40:], BASE_SEPOLIA))
        elif methode == "eth_getTransactionReceipt":
            bloc = next((n for n, r in enumerate(etat["reglees"], 1) if r["transaction"] == parametres[0]), None)
            resultat = None if bloc is None else {"status": "0x1", "blockNumber": hex(bloc), "transactionHash": parametres[0]}
        else:
            return {"jsonrpc": "2.0", "id": demande.get("id"), "error": {"code": -32601, "message": "inconnue"}}
        return {"jsonrpc": "2.0", "id": demande.get("id"), "result": resultat}

    return app


def crediter(role, montant):
    """Ce que fait le faucet : créditer une adresse, ici au registre qui tient lieu du réseau de test."""
    with registre.modifier(BASE_SEPOLIA) as etat:
        adresse = portefeuilles.adresse(role)
        registre.fixer_solde(etat, adresse, registre.solde(etat, adresse, BASE_SEPOLIA)
                             + registre.en_unites(montant, BASE_SEPOLIA.decimales), BASE_SEPOLIA)


def port_ferme():
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


def regler(copie, facilitator_url, point_d_acces_url, reseau="local"):
    """Les réglages de la copie : les adresses des doubles, à la place des services publics."""
    chemin = copie / "equipe" / "reglages.toml"
    texte = chemin.read_text(encoding="utf-8")
    texte = re.sub(r'facilitator = "https://[^"]+"', f'facilitator = "{facilitator_url}"', texte)
    texte = re.sub(r'point_d_acces = "https://[^"]+"', f'point_d_acces = "{point_d_acces_url}"', texte)
    texte = texte.replace('reseau = "local"', f'reseau = "{reseau}"')
    chemin.write_text(texte, encoding="utf-8")
    return copie


@pytest.fixture
def portefeuilles_de_test():
    """Les deux portefeuilles ; le registre du test tient lieu du réseau de test, vide."""
    return {role: portefeuilles.creer(role) for role in portefeuilles.ROLES}


@pytest.fixture(params=[False, True], ids=["refus-200", "reglement-400"])
def doubles(request):
    signatures = []
    with serveurs.EnFond(facilitator_public(signatures, request.param)) as f, serveurs.EnFond(point_d_acces()) as p:
        yield f.url, p.url, signatures


@pytest.fixture
def doubles_polis():
    """Les doubles, sans le refus brut au règlement : pour les tests où le règlement doit passer."""
    signatures = []
    with serveurs.EnFond(facilitator_public(signatures)) as f, serveurs.EnFond(point_d_acces()) as p:
        yield f.url, p.url, signatures


def traces_de_paiement(racine):
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted((racine / "traces" / "paiements").rglob("*.json"))]


# --- La liste fermée et les réglages ---------------------------------------------


def test_reglages_livres():
    from kit import reglages

    reglages.choisir_reseau("base-sepolia")
    reglage = reglages.lire()
    assert reglage.reseau is BASE_SEPOLIA
    assert reglage.facilitator == "https://x402.org/facilitator"
    assert reglage.point_d_acces == "https://sepolia.base.org"
    reglages.choisir_reseau("local")
    assert reglages.lire().point_d_acces is None and reglages.lire().reseau is LOCAL


# --- L'essai sur le réseau de test --------------------------------------------------


def test_essai_reseau_de_test(tmp_path, portefeuilles_de_test, doubles_polis):
    facilitator_url, point_d_acces_url, _ = doubles_polis
    crediter("acheteur", "5")
    copie = regler(copier_kit(tmp_path / "copie"), facilitator_url, point_d_acces_url)

    code, sortie = lancer_garde(copie, "essai", "--reseau", "base-sepolia")

    assert code == 0, sortie
    vendeur = portefeuilles_de_test["vendeur"]
    for morceau in (
        "Essai de la boucle de paiement, sur le réseau base-sepolia",
        f"facilitator {facilitator_url} : répond et déclare base-sepolia",
        f"point d'accès {point_d_acces_url} : répond et sert base-sepolia",
        "soldes avant : acheteur 5, vendeur 0 USDC",
        f"402 : GET /proverbe coûte 0.01 USDC, à payer à {vendeur}",
        "sur l'explorateur : https://sepolia.basescan.org/tx/0x",
        "confirmée dans le bloc 1",
        "soldes : acheteur 5 → 4.99, vendeur 0 → 0.01 USDC",
    ):
        assert morceau in sortie, sortie
    assert sortie.strip().splitlines()[-1] == "RÉUSSITE"
    (trace,) = traces_de_paiement(copie)
    paiement = trace["evenements"][1]
    assert (paiement["network"], paiement["asset"], paiement["amount"], paiement["payment_status"]) == (
        "eip155:84532", "USDC", "0.01", "success")


def test_signature_recopiee_par_le_facilitator(tmp_path, portefeuilles_de_test, doubles, request):
    # Le facilitator refuse, et recopie la signature dans son message : à la
    # vérification, l'acheteur étant vide ; ou au règlement, par un code 400.
    facilitator_url, point_d_acces_url, signatures = doubles
    reglement_brut = "reglement-400" in request.node.callspec.id
    if reglement_brut:
        crediter("acheteur", "5")
    copie = regler(copier_kit(tmp_path / "copie"), facilitator_url, point_d_acces_url)

    code, sortie = lancer_garde(copie, "essai", "--reseau", "base-sepolia")

    assert code == 1, sortie
    if reglement_brut:
        # Une raison inconnue, et longue : en une phrase, puis entière avec --detail seulement.
        assert sortie.strip().splitlines()[-1] == (
            "ÉCHEC : paiement refusé, pour une raison que le kit ne connaît pas : Facilitator settle failed (400).")
        assert "Raison entière" not in sortie
        crediter("acheteur", "5")
        code, en_detail = lancer_garde(copie, "essai", "--reseau", "base-sepolia", "--detail")
        assert code == 1 and "         Raison entière : Facilitator settle failed (400): " in en_detail
        sortie += en_detail
    else:
        assert "ÉCHEC : solde insuffisant (invalid_exact_evm_insufficient_balance)" in sortie
        assert "Que faire : dote l'acheteur au faucet ; uv run kit portefeuille doter acheteur --reseau base-sepolia" in sortie
        assert "--reseau local marche sans connexion" in sortie
    # Le refus a bien porté la signature, et elle n'atteint ni la console, ni la trace.
    assert signatures, "le facilitator n'a rien reçu"
    trace, *autres = traces_de_paiement(copie)
    ecrit = (sortie + json.dumps([trace, *autres])).lower()
    for signature in signatures:
        brute = signature.lower().removeprefix("0x")
        for morceau in (brute, brute[:64], brute[64:128]):
            assert morceau not in ecrit
    if not reglement_brut:
        assert trace["evenements"][1]["payment_status"] == "invalid_exact_evm_insufficient_balance"


def test_essai_facilitator_injoignable(tmp_path, portefeuilles_de_test, doubles_polis):
    _, point_d_acces_url, _ = doubles_polis
    ferme = f"http://127.0.0.1:{port_ferme()}"
    copie = regler(copier_kit(tmp_path / "copie"), ferme, point_d_acces_url)

    code, sortie = lancer_garde(copie, "essai", "--reseau", "base-sepolia")

    assert code == 1, sortie
    assert sortie.strip().splitlines()[-2:] == [
        f"         Que faire : vérifie ta connexion, puis son adresse dans equipe/reglages.toml. {reseau_de_test.REPLI}",
        f"ÉCHEC : le facilitator ({ferme}) ne répond pas (ConnectError).",
    ]
    assert not (copie / "traces" / "paiements").exists()  # rien n'a été demandé au vendeur


def test_solde_et_doter(tmp_path, portefeuilles_de_test, doubles_polis):
    facilitator_url, point_d_acces_url, _ = doubles_polis
    crediter("acheteur", "2.5")
    copie = regler(copier_kit(tmp_path / "copie"), facilitator_url, point_d_acces_url, reseau="base-sepolia")

    code, sortie = lancer_garde(copie, "portefeuille", "solde", "acheteur")
    assert (code, sortie.strip()) == (0, "acheteur : 2.5 USDC sur le réseau base-sepolia")

    # doter n'envoie rien : il dit où aller et quelle adresse coller, sans montant ni délai, qui changent.
    for appel in (["doter", "acheteur"], ["doter", "acheteur", "5"]):
        code, sortie = lancer_garde(copie, "portefeuille", *appel)
        assert code == 0, sortie
        assert "https://faucet.circle.com" in sortie and portefeuilles_de_test["acheteur"] in sortie
        assert not re.search(r"\d+(?:[.,]\d+)? ?(?:USDC|\$|dollars?|heures?|minutes?|h\b)", sortie), sortie
    assert portefeuilles.solde("acheteur", BASE_SEPOLIA, point_d_acces_url) == "2.5"


# --- Quand le réseau résiste --------------------------------------------------------


def test_point_d_acces_injoignable():
    ferme = f"http://127.0.0.1:{port_ferme()}"
    with pytest.raises(reseau_de_test.Injoignable) as panne:
        reseau_de_test.verifier(ferme, BASE_SEPOLIA)
    assert panne.value.cause == f"le point d'accès au réseau de test ({ferme}) ne répond pas (ConnectError)."
    assert panne.value.que_faire.endswith("--reseau local marche sans connexion.")


def test_delai_depasse(monkeypatch):
    monkeypatch.setattr(reseau_de_test, "DELAI_S", 0.3)
    with socket.socket() as muet:  # il accepte la connexion, et ne répond jamais
        muet.bind(("127.0.0.1", 0))
        muet.listen(1)
        url = f"http://127.0.0.1:{muet.getsockname()[1]}"
        with pytest.raises(reseau_de_test.Injoignable) as panne:
            reseau_de_test.declare(url, BASE_SEPOLIA)
    assert panne.value.cause == f"le facilitator ({url}) n'a pas répondu en 0.3 secondes."
    assert "le réseau de la salle le filtre peut-être" in panne.value.que_faire


def test_reponses_qui_ne_vont_pas():
    app = FastAPI()

    @app.get("/trop/supported")
    def trop():
        return JSONResponse({}, status_code=429)

    @app.get("/autre/supported")
    def autre():
        return {"kinds": [{"x402Version": 2, "scheme": "exact", "network": LOCAL.identifiant}]}

    with serveurs.EnFond(app) as service, serveurs.EnFond(point_d_acces(chaine=LOCAL.identifiant)) as ailleurs:
        with pytest.raises(reseau_de_test.Injoignable, match="limite les demandes"):
            reseau_de_test.declare(f"{service.url}/trop", BASE_SEPOLIA)
        with pytest.raises(reseau_de_test.Injoignable, match="ne déclare pas le réseau base-sepolia"):
            reseau_de_test.declare(f"{service.url}/autre", BASE_SEPOLIA)
        with pytest.raises(reseau_de_test.Injoignable, match="sert la chaîne 402402, pas base-sepolia"):
            reseau_de_test.verifier(ailleurs.url, BASE_SEPOLIA)


def test_controle_reseau_de_test(tmp_path, doubles_polis):
    facilitator_url, point_d_acces_url, _ = doubles_polis
    copie = regler(copier_kit(tmp_path / "copie"), facilitator_url, point_d_acces_url, reseau="base-sepolia")
    assert controle.verifier_reseau_de_test(copie) == [
        (True, f"facilitator : {facilitator_url} répond et déclare base-sepolia", None),
        (True, f"point d'accès : {point_d_acces_url} répond et sert base-sepolia", None),
    ]
    ferme = f"http://127.0.0.1:{port_ferme()}"
    (facilitator_ko, _) = controle.verifier_reseau_de_test(regler(copier_kit(tmp_path / "ko"), ferme, point_d_acces_url,
                                                                  reseau="base-sepolia"))
    assert facilitator_ko[0] is False and "ne répond pas" in facilitator_ko[1]
    # Sur le réseau local, rien ne sort de la machine.
    assert controle.verifier_reseau_de_test(copier_kit(tmp_path / "local")) == []


def test_controle_hors_ligne_ne_sort_pas(tmp_path, monkeypatch, capsys):
    # Le réseau de test choisi dans les réglages, avec les adresses publiques du kit :
    # --hors-ligne n'essaie même pas de résoudre leur nom.
    portefeuilles.creer("acheteur"), portefeuilles.creer("vendeur")
    portefeuilles.doter("acheteur", "5", LOCAL)
    copie = copier_kit(tmp_path / "copie")
    reglages_toml = copie / "equipe" / "reglages.toml"
    reglages_toml.write_text(reglages_toml.read_text(encoding="utf-8").replace('reseau = "local"', 'reseau = "base-sepolia"'),
                             encoding="utf-8")
    resoudre = socket.getaddrinfo

    def resoudre_local(hote, *reste, **options):
        assert hote in ("127.0.0.1", "localhost", None), f"résolution hors de la machine : {hote!r}"
        return resoudre(hote, *reste, **options)

    monkeypatch.setattr(socket, "getaddrinfo", resoudre_local)
    assert socket.socket.connect is refuser_le_reseau  # le garde-réseau de conftest.py est posé

    assert controle.controler(copie, hors_ligne=True) == 0
    sortie = capsys.readouterr().out
    assert "OK     réseau : base-sepolia, dans la liste du kit (eip155:84532)" in sortie
    assert "INFO   facilitator et point d'accès du réseau de test : non contrôlés, --hors-ligne ne sort pas de la machine" in sortie
    assert sortie.strip().splitlines()[-1] == "RÉUSSITE"
