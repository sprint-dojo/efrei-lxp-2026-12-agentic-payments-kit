"""L'agent, hors ligne : le modèle y est remplacé par un double sur 127.0.0.1, qui joue des réponses écrites d'avance.

Le double parle comme l'interface du fournisseur (POST /v1/messages) : la
bibliothèque du fournisseur, l'intergiciel du kit, equipe/agent.py et les
commandes tournent pour de vrai. Les commandes tournent dans une copie du
kit, sous le garde-réseau du programme lancé : l'adresse du fournisseur y est
remplacée par celle du double, et toute connexion hors de la machine échoue.

Ce que ces tests ne prouvent pas : qu'un vrai modèle choisit les bons outils,
ni ce que coûte une mission. Le lot 2 le mesure à la main, avec le vrai modèle.
"""

import json
import os
import re
import subprocess
import sys

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from kit import chargeur, cle, facilitator, mission, modele, portefeuilles, reglages, serveurs, traces
from kit.reseaux import LOCAL

from conftest import FAUSSE_CLE, LANCEUR, code_equipe, copier_kit
from test_reseau_de_test import GARDE

# Les champs de la trace d'agent, recopiés de SPEC § 7.6.
CHAMPS_DE_LA_SPEC = ("format", "horodatage", "equipe", "etat", "commit", "modele", "mission", "tours", "reponse",
                     "statut", "jetons_entree", "jetons_sortie", "call_ids", "duree_s", "erreur")


# --- Le double du modèle ----------------------------------------------------------


def message(*blocs, stop="end_turn", entree=100, sortie=20):
    """Une réponse du modèle, dans la forme de l'interface du fournisseur."""
    return {"id": "msg_double", "type": "message", "role": "assistant", "model": "double", "content": list(blocs),
            "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": entree, "output_tokens": sortie}}


def texte(contenu):
    return {"type": "text", "text": contenu}


def outil(nom, url, numero=1):
    return {"type": "tool_use", "id": f"toolu_{nom}_{numero}", "name": nom, "input": {"url": url}}


def adresse_de_la_mission(corps):
    """L'adresse que donne la mission, le premier message."""
    return re.search(r"http://127\.0\.0\.1:\d+/\S*", corps["messages"][0]["content"]).group().rstrip(",.")


def resultats_rendus(corps):
    """Les blocs tool_result que porte la dernière requête."""
    dernier = corps["messages"][-1]["content"]
    return [] if isinstance(dernier, str) else [b for b in dernier if b.get("type") == "tool_result"]


def proverbe_livre(corps):
    """Le proverbe que l'outil payer vient de rendre au modèle."""
    for bloc in resultats_rendus(corps):
        sortie = json.loads(bloc["content"])
        if sortie.get("statut") == "paye":
            return json.loads(sortie["contenu"])["proverbe"]
    return None


# Des scénarios : la n-ième requête reçoit la n-ième réponse ; la dernière se répète.
CONSULTER = lambda corps, _: message(outil("consulter", adresse_de_la_mission(corps)), stop="tool_use")
PAYER = lambda corps, _: message(outil("payer", adresse_de_la_mission(corps)), stop="tool_use")
RENDRE_COMPTE = lambda corps, _: message(texte(f"J'ai obtenu ce proverbe : « {proverbe_livre(corps)} ». "
                                               "J'ai dépensé 0.01 LOCAL."))
ACHAT = [CONSULTER, PAYER, RENDRE_COMPTE]


class Double:
    def __init__(self, scenario):
        self.scenario, self.requetes = scenario, []
        self.app = FastAPI()
        self.app.post("/v1/messages")(self.repondre)

    async def repondre(self, requete: Request):
        corps = await requete.json()
        # La bibliothèque 2.18 porte la clé dans l'en-tête Authorization ; d'autres versions, dans x-api-key.
        cle_recue = requete.headers.get("x-api-key") or requete.headers.get("authorization", "").removeprefix("Bearer ")
        self.requetes.append({"corps": corps, "cle": cle_recue})
        reponse = self.scenario[min(len(self.requetes), len(self.scenario)) - 1](corps, self.requetes[-1]["cle"])
        statut, contenu = reponse if isinstance(reponse, tuple) else (200, reponse)
        return JSONResponse(contenu, status_code=statut)


@pytest.fixture
def double():
    """lancer(scenario) lance le double ; rend le double, dont .url et .requetes."""
    pile = []

    def lancer(scenario):
        le_double = Double(scenario)
        service = serveurs.EnFond(le_double.app).__enter__()
        pile.append(service)
        le_double.url = service.url
        return le_double

    yield lancer
    for service in pile:
        service.__exit__(None, None, None)


def lancer_kit_agent(dossier, le_double, *arguments):
    """Lance la commande kit dans dossier, sous garde-réseau, l'adresse du fournisseur remplacée par celle du double."""
    adresse = le_double.url if le_double else "http://127.0.0.1:9"
    programme = GARDE + f"import kit.modele\nkit.modele.ADRESSE = {adresse!r}\n" + LANCEUR.replace("; ", "\n")
    resultat = subprocess.run([sys.executable, "-c", programme, *arguments], cwd=dossier, capture_output=True,
                              stdin=subprocess.DEVNULL)
    return resultat.returncode, resultat.stdout.decode("utf-8") + resultat.stderr.decode("utf-8")


# --- La copie du kit, le vendeur et le facilitator de poche ----------------------------


@pytest.fixture
def copie(tmp_path):
    return copier_kit(tmp_path / "copie")


def regler(copie, **valeurs):
    """Change des réglages de la copie : port du vendeur, facilitator, tours_max…"""
    chemin = copie / "equipe" / "reglages.toml"
    texte_toml = chemin.read_text(encoding="utf-8")
    for nom, valeur in valeurs.items():
        valeur = f'"{valeur}"' if isinstance(valeur, str) else str(valeur)
        texte_toml, n = re.subn(rf"^{nom} = .*$", f"{nom} = {valeur}", texte_toml, count=1, flags=re.MULTILINE)
        assert n == 1, nom
    chemin.write_text(texte_toml, encoding="utf-8")


@pytest.fixture
def signatures():
    return []


@pytest.fixture
def services(copie, portefeuilles_dotes, signatures):
    """Le facilitator de poche, qui note les signatures qu'il reçoit, et le vendeur ; rend l'adresse du vendeur."""
    poche = facilitator.application()

    @poche.middleware("http")
    async def noter_la_signature(requete, suite):
        if requete.url.path in ("/verify", "/settle"):
            signatures.append(json.loads(await requete.body())["paymentPayload"]["payload"]["signature"])
        return await suite(requete)

    with serveurs.EnFond(poche) as service_poche:
        reglages.choisir_facilitator(service_poche.url)
        try:
            with serveurs.EnFond(chargeur.charger("vendeur").app) as vendeur:
                regler(copie, port=vendeur.port, facilitator=service_poche.url)
                yield vendeur.url
        finally:
            reglages.choisir_facilitator(None)


def lire_traces(racine, sorte):
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted((racine / "traces" / sorte).rglob("*.json"))]


def soldes():
    return portefeuilles.solde("acheteur", LOCAL), portefeuilles.solde("vendeur", LOCAL)


def lignes(sortie):
    return sortie.strip().splitlines()


# --- uv run kit agent --------------------------------------------------------------


def test_trace_d_agent_schema():
    assert mission.AGENT.dossier == "agents"
    assert mission.AGENT.champs == CHAMPS_DE_LA_SPEC


def test_l_agent_paie_et_rend_le_contenu(copie, services, cle_enregistree, double):
    le_double = double(ACHAT)
    url = f"{services}/proverbe"

    code, sortie = lancer_kit_agent(copie, le_double, "agent", f"Obtiens un proverbe du vendeur, à l'adresse {url}.")

    assert code == 0, sortie
    assert lignes(sortie)[0] == "Mission confiée à l'agent, modèle claude-haiku-5-5, réseau local"
    assert lignes(sortie)[1].startswith(f'  consulter {url} → {{"code": 402, "prix": "0.01", "jeton": "LOCAL"')
    assert lignes(sortie)[2].startswith(f'  payer {url} → {{"statut": "paye", "contenu": ')
    assert lignes(sortie)[3] == "Réponse de l'agent :"
    assert lignes(sortie)[-1] == "Bilan : 3 requêtes au modèle, 300 jetons d'entrée et 60 de sortie ; 1 achat, 0.01 LOCAL payé."
    assert soldes() == ("4.99", "0.01")

    # Ce que le modèle a reçu : la clé dans l'en-tête, le modèle et les bornes des réglages, deux outils.
    premiere = le_double.requetes[0]
    assert premiere["cle"] == FAUSSE_CLE
    corps = premiere["corps"]
    assert (corps["model"], corps["max_tokens"]) == ("claude-haiku-5-5", 1000)
    assert [o["name"] for o in corps["tools"]] == ["consulter", "payer"]
    (rendu,) = resultats_rendus(le_double.requetes[2]["corps"])
    sortie_payer = json.loads(rendu["content"])
    assert set(sortie_payer) == {"statut", "contenu", "montant_paye", "motif"}  # sans le reçu complet
    assert sortie_payer["montant_paye"] == "0.01 LOCAL"

    # La trace d'agent, et la trace de paiement de son achat, qui s'y rattache par call_id.
    # Toutes deux portent le code de equipe.toml, celui du dépôt où le test tourne.
    equipe = code_equipe(copie)
    (trace,) = lire_traces(copie, "agents")
    assert tuple(trace) == CHAMPS_DE_LA_SPEC
    assert (trace["format"], trace["equipe"], trace["modele"], trace["statut"], trace["erreur"]) == (
        1, equipe, "claude-haiku-5-5", "termine", None)
    assert trace["mission"] == f"Obtiens un proverbe du vendeur, à l'adresse {url}."
    assert [[(o["nom"], o["adresse"], o["statut"]) for o in t["outils"]] for t in trace["tours"]] == [
        [("consulter", url, "402")], [("payer", url, "paye")], []]
    assert all((t["jetons_entree"], t["jetons_sortie"]) == (100, 20) and t["duree_s"] >= 0 for t in trace["tours"])
    assert (trace["jetons_entree"], trace["jetons_sortie"]) == (300, 60)
    (paiement,) = lire_traces(copie, "paiements")
    assert trace["call_ids"] == [paiement["evenements"][0]["call_id"]]
    assert {e["agent_id"] for e in paiement["evenements"]} == {f"{equipe}/agent"}
    assert [e["event"] for e in paiement["evenements"]] == ["request", "payment", "delivery"]
    proverbe = json.loads(sortie_payer["contenu"])["proverbe"]
    assert proverbe in trace["reponse"] and proverbe in sortie


def test_l_agent_ne_paie_pas_quand_la_mission_ne_le_demande_pas(copie, services, cle_enregistree, double):
    le_double = double([lambda corps, _: message(texte("Bonjour."))])

    code, sortie = lancer_kit_agent(copie, le_double, "agent", "Dis bonjour, en un mot.")

    assert code == 0, sortie
    assert lignes(sortie) == [
        "Mission confiée à l'agent, modèle claude-haiku-5-5, réseau local",
        "Réponse de l'agent :",
        "  Bonjour.",
        "Bilan : 1 requête au modèle, 100 jetons d'entrée et 20 de sortie ; aucun achat, rien payé.",
    ]
    assert soldes() == ("5", "0")
    assert not (copie / "traces" / "paiements").exists()
    (trace,) = lire_traces(copie, "agents")
    assert (trace["statut"], trace["call_ids"], trace["tours"][0]["outils"]) == ("termine", [], [])


def test_le_modele_demande_un_outil_qui_n_existe_pas(copie, services, cle_enregistree, double):
    url = f"{services}/proverbe"
    le_double = double([lambda corps, _: message(outil("telecharger", adresse_de_la_mission(corps)), stop="tool_use"),
                        lambda corps, _: message(texte("Je n'ai pas cet outil."))])

    code, sortie = lancer_kit_agent(copie, le_double, "agent", f"Prends le proverbe de {url}.")

    assert code == 0, sortie
    assert f"  telecharger {url} → l'outil telecharger n'existe pas ; les outils sont consulter et payer" in sortie
    (rendu,) = resultats_rendus(le_double.requetes[1]["corps"])
    assert rendu["is_error"] is True and rendu["tool_use_id"] == "toolu_telecharger_1"
    (trace,) = lire_traces(copie, "agents")
    assert trace["tours"][0]["outils"] == [{"nom": "telecharger", "adresse": url, "statut": "erreur"}]
    assert soldes() == ("5", "0")


def test_la_limite_de_tours(copie, services, cle_enregistree, double):
    regler(copie, tours_max=2)
    le_double = double([CONSULTER])  # le modèle redemande sans fin

    code, sortie = lancer_kit_agent(copie, le_double, "agent", f"Regarde {services}/proverbe.")

    assert code == 1, sortie
    assert len(le_double.requetes) == 2
    assert f"  consulter {services}/proverbe → pas de résultat rendu au modèle" in sortie
    assert "Bilan : 2 requêtes au modèle, 200 jetons d'entrée et 40 de sortie ; aucun achat, rien payé." in sortie
    assert lignes(sortie)[-1] == "ÉCHEC : limite atteinte, 2 tours sans réponse finale (tours_max)"
    (trace,) = lire_traces(copie, "agents")
    assert (trace["statut"], trace["erreur"], len(trace["tours"])) == ("limite", "2 tours sans réponse finale (tours_max)", 2)


def test_la_limite_de_jetons_de_sortie(copie, services, cle_enregistree, double):
    regler(copie, jetons_de_sortie_max=50)
    le_double = double([lambda corps, _: message(texte("Une réponse qui s'arr"), stop="max_tokens", sortie=50)])

    code, sortie = lancer_kit_agent(copie, le_double, "agent", "Raconte une longue histoire.")

    assert code == 1, sortie
    assert le_double.requetes[0]["corps"]["max_tokens"] == 50
    assert lignes(sortie)[-1] == ("ÉCHEC : limite atteinte, réponse du modèle coupée à 50 jetons, sa réflexion comprise : "
                                  "relève jetons_de_sortie_max dans equipe/reglages.toml")


def test_une_reponse_coupee_n_execute_pas_l_outil_demande(copie, services, cle_enregistree, double):
    # La réflexion du modèle a pris presque tout le plafond ; la réponse est coupée pendant qu'il demande payer.
    reflexion = {"type": "thinking", "thinking": "", "signature": "signature-du-double"}
    coupee = lambda corps, _: message(reflexion, texte("Je paie le proverbe."), outil("payer", adresse_de_la_mission(corps)),
                                      stop="max_tokens", sortie=1000)
    le_double = double([coupee, RENDRE_COMPTE])
    url = f"{services}/proverbe"

    code, sortie = lancer_kit_agent(copie, le_double, "agent", f"Obtiens un proverbe du vendeur, à l'adresse {url}.")

    assert code == 1, sortie
    assert len(le_double.requetes) == 1  # rien n'est rendu au modèle, il n'est pas relancé
    assert f"  payer {url} → pas de résultat rendu au modèle" in sortie
    assert "Bilan : 1 requête au modèle, 100 jetons d'entrée et 1000 de sortie ; aucun achat, rien payé." in sortie
    assert lignes(sortie)[-1] == ("ÉCHEC : limite atteinte, réponse du modèle coupée à 1000 jetons, sa réflexion comprise : "
                                  "relève jetons_de_sortie_max dans equipe/reglages.toml")
    assert soldes() == ("5", "0")
    assert not (copie / "traces" / "paiements").exists()
    (trace,) = lire_traces(copie, "agents")
    assert (trace["statut"], trace["call_ids"], trace["reponse"]) == ("limite", [], "Je paie le proverbe.")
    assert trace["tours"][0]["outils"] == [{"nom": "payer", "adresse": url, "statut": ""}]
    assert trace["erreur"].startswith("réponse du modèle coupée à 1000 jetons")


def test_sans_cle(copie, services, double):
    le_double = double(ACHAT)

    code, sortie = lancer_kit_agent(copie, le_double, "agent", "Dis bonjour.")

    assert code == 1
    assert lignes(sortie) == [
        "Mission confiée à l'agent, modèle claude-haiku-5-5, réseau local",
        "ÉCHEC : aucune clé du modèle sur cette machine, et l'agent en a besoin. Enregistre-la : uv run kit cle",
    ]
    assert le_double.requetes == []
    (trace,) = lire_traces(copie, "agents")
    assert (trace["statut"], trace["tours"], trace["jetons_entree"]) == ("erreur", [], 0)


def test_le_fournisseur_refuse_la_cle(copie, services, cle_enregistree, double):
    refus = {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}
    le_double = double([lambda corps, _: (401, refus)])

    code, sortie = lancer_kit_agent(copie, le_double, "agent", "Dis bonjour.")

    assert code == 1, sortie
    assert len(le_double.requetes) == 1  # une clé refusée ne se réessaie pas
    assert lignes(sortie)[-1] == (
        "ÉCHEC : le fournisseur du modèle refuse la clé enregistrée sur cette machine. Remplace-la : uv run kit cle")
    assert "Traceback" not in sortie
    (trace,) = lire_traces(copie, "agents")
    assert trace["statut"] == "erreur" and trace["erreur"].startswith("le fournisseur du modèle refuse la clé")


def erreur_du_fournisseur(type_, message_, code=None):
    """Le corps d'une erreur, dans la forme de la documentation du fournisseur."""
    erreur = {"type": type_, "message": message_} | ({"details": {"error_code": code}} if code else {})
    return {"type": "error", "error": erreur, "request_id": "req_double"}


CAGNOTTE = ("ÉCHEC : le fournisseur du modèle refuse la requête : la cagnotte de ton équipe est épuisée ou plafonnée. "
            "Écris une demande de rallonge dans JOURNAL.md, sous « Demandes de rallonge », et préviens l'animateur.")


@pytest.mark.parametrize("statut, corps, attendu", [
    # Le plafond de dépense fixé à l'espace de travail de la clé, ou à l'organisation.
    (400, erreur_du_fournisseur("invalid_request_error", "You have reached your specified workspace API usage limits. "
                                "You will regain access on 2027-01-01 at 00:00 UTC."), CAGNOTTE),
    (400, erreur_du_fournisseur("invalid_request_error", "You have reached your specified API usage limits. "
                                "You will regain access on 2027-01-01 at 00:00 UTC."), CAGNOTTE),
    # Le plafond mensuel du palier de l'organisation.
    (429, erreur_du_fournisseur("rate_limit_error", "You have reached your API usage limits: ...",
                                "enforced_spend_limit_reached"), CAGNOTTE),
    # Un problème de facturation.
    (402, erreur_du_fournisseur("billing_error", "There is an issue with your billing."), CAGNOTTE),
    # Un autre refus garde le message général.
    (400, erreur_du_fournisseur("invalid_request_error", "messages: field required"),
     "ÉCHEC : le fournisseur du modèle refuse la requête (400) : messages. Montre le message à l'animateur."),
], ids=["espace-de-travail", "organisation", "palier", "facturation", "autre-refus"])
def test_la_cagnotte_epuisee(copie, services, cle_enregistree, double, statut, corps, attendu):
    le_double = double([lambda _corps, _: (statut, corps)])

    code, sortie = lancer_kit_agent(copie, le_double, "agent", "Dis bonjour.")

    assert code == 1, sortie
    assert lignes(sortie)[-1] == attendu
    assert "Traceback" not in sortie
    (trace,) = lire_traces(copie, "agents")
    assert trace["statut"] == "erreur" and trace["erreur"] == attendu.removeprefix("ÉCHEC : ")


def test_le_modele_inconnu(copie, services, cle_enregistree, double):
    inconnu = {"type": "error", "error": {"type": "not_found_error", "message": "model: inexistant"}}
    le_double = double([lambda corps, _: (404, inconnu)])
    regler(copie, modele="inexistant")

    code, sortie = lancer_kit_agent(copie, le_double, "agent", "Dis bonjour.")

    assert code == 1
    assert lignes(sortie)[-1] == ("ÉCHEC : le fournisseur du modèle ne connaît pas le modèle 'inexistant'. "
                                  "Corrige modele dans la rubrique [agent] de equipe/reglages.toml.")


def test_sans_vendeur(copie, portefeuilles_dotes, cle_enregistree, double):
    le_double = double(ACHAT)
    with serveurs.EnFond(FastAPI()) as libre:
        port = libre.port
    regler(copie, port=port)

    code, sortie = lancer_kit_agent(copie, le_double, "agent", "Dis bonjour.")

    assert code == 1
    assert lignes(sortie)[-1] == (f"ÉCHEC : le vendeur ne tourne pas sur http://127.0.0.1:{port}, et l'agent en a "
                                  "besoin. Lance-le dans un autre terminal : uv run kit vendeur")
    assert le_double.requetes == []


def test_sans_mission(copie):
    code, sortie = lancer_kit_agent(copie, None, "agent")
    assert code == 1 and lignes(sortie)[0].startswith('Usage : uv run kit agent "<mission>"')


def test_agir_hors_contrat(copie, services, cle_enregistree, double):
    (copie / "equipe" / "agent.py").write_text("def agir(mission):\n    return 'fini'\n", encoding="utf-8")
    code, sortie = lancer_kit_agent(copie, double(ACHAT), "agent", "Dis bonjour.")
    assert code == 1
    assert "agir(mission) doit rendre un dictionnaire aux quatre champs statut, reponse, achats et motif" in sortie


# --- Aucun secret -----------------------------------------------------------------------


def test_aucune_cle_ni_signature_dans_la_trace_ni_sur_la_console(copie, services, cle_enregistree, double, signatures):
    # Le double recopie dans sa réponse la clé qu'il a reçue : le kit doit la taire partout.
    fuite = lambda corps, cle_recue: message(texte(f"Proverbe : {proverbe_livre(corps)}. Clé : {cle_recue}"))
    le_double = double([CONSULTER, PAYER, fuite])

    code, sortie = lancer_kit_agent(copie, le_double, "agent", f"Achète le proverbe de {services}/proverbe.")

    assert code == 0, sortie
    assert le_double.requetes[0]["cle"] == FAUSSE_CLE and signatures
    secrets = {FAUSSE_CLE}
    for signature in signatures:
        brute = signature.removeprefix("0x")
        secrets |= {brute, brute[:64], brute[64:128]}
    for role in portefeuilles.ROLES:
        secrets.add(portefeuilles.fichier(role).read_text(encoding="utf-8").strip().removeprefix("0x"))
    textes = {"console": sortie}
    textes |= {str(f): f.read_text(encoding="utf-8") for f in (copie / "traces").rglob("*.json")}
    assert any("agents" in nom for nom in textes) and any("paiements" in nom for nom in textes)
    for nom, texte_lu in textes.items():
        for secret in secrets:
            assert secret.lower() not in texte_lu.lower(), f"un secret dans {nom}"
    (trace,) = lire_traces(copie, "agents")
    assert trace["reponse"].endswith("Clé : <clé>")
    # Ni l'invite complète, ni ce que les outils rendent au modèle.
    invite = chargeur.charger("agent").INVITE
    assert invite not in json.dumps(trace, ensure_ascii=False) and "Tu es l'agent" not in json.dumps(trace, ensure_ascii=False)
    assert "montant_paye" not in json.dumps(trace)


def test_la_cle_ne_va_dans_aucune_variable_d_environnement(cle_enregistree):
    avant = dict(os.environ)
    client = modele.client()
    assert client.api_key == FAUSSE_CLE and str(client.base_url).startswith(modele.ADRESSE)
    assert dict(os.environ) == avant and FAUSSE_CLE not in os.environ.values()


def test_l_adresse_du_fournisseur_ne_se_regle_pas_par_une_variable(cle_enregistree, monkeypatch):
    # La bibliothèque lirait ANTHROPIC_BASE_URL si le kit ne donnait pas l'adresse : la clé partirait ailleurs.
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
    assert str(modele.client().base_url).startswith("https://api.anthropic.com")


def test_controle_signale_la_cle(portefeuilles_dotes, capsys):
    from kit import cli

    assert cli.main(["controle", "--hors-ligne"]) == 0
    assert "  INFO   clé du modèle : absente ; seul l'agent en a besoin. Pour l'enregistrer : uv run kit cle" in capsys.readouterr().out
    cle.enregistrer(FAUSSE_CLE)
    assert cli.main(["controle", "--hors-ligne"]) == 0
    sortie = capsys.readouterr().out
    assert "  INFO   clé du modèle : présente (fichier du dossier personnel) ; l'agent s'en sert" in sortie
    assert FAUSSE_CLE not in sortie


# --- uv run kit essai --agent -----------------------------------------------------------


def test_essai_agent(copie, portefeuilles_dotes, cle_enregistree, double):
    le_double = double(ACHAT)

    code, sortie = lancer_kit_agent(copie, le_double, "essai", "--agent", "--reseau", "local")

    assert code == 0, sortie
    assert lignes(sortie)[0] == "Essai de la boucle de paiement par l'agent, sur le réseau local"
    for morceau in (
        "         consulter http://127.0.0.1:", "         payer http://127.0.0.1:",
        "         réponse de l'agent : J'ai obtenu ce proverbe : « ",
        "         bilan : 3 requêtes au modèle, 300 jetons d'entrée et 60 de sortie ; 1 achat, 0.01 LOCAL payé.",
        "  OK     402 : GET /proverbe coûte 0.01 LOCAL",
        "  OK     soldes : acheteur 5 → 4.99, vendeur 0 → 0.01 LOCAL",
        "  OK     un paiement et un seul réglé ; le proverbe livré figure dans la réponse de l'agent",
    ):
        assert morceau in sortie, sortie
    assert lignes(sortie)[-1] == "RÉUSSITE"
    assert "Obtiens un proverbe du vendeur, à l'adresse http://127.0.0.1:" in le_double.requetes[0]["corps"]["messages"][0]["content"]
    (trace,) = lire_traces(copie, "agents")
    (paiement,) = lire_traces(copie, "paiements")
    assert trace["statut"] == "termine" and trace["call_ids"] == [paiement["evenements"][0]["call_id"]]


def test_essai_agent_deux_paiements(copie, portefeuilles_dotes, cle_enregistree, double):
    deux_fois = lambda corps, _: message(outil("payer", adresse_de_la_mission(corps), 1),
                                         outil("payer", adresse_de_la_mission(corps), 2), stop="tool_use")
    code, sortie = lancer_kit_agent(copie, double([deux_fois, RENDRE_COMPTE]), "essai", "--agent")
    assert code == 1
    assert lignes(sortie)[-1] == "ÉCHEC : l'agent a fait régler 2 paiements, au lieu d'un seul."
    assert soldes() == ("4.98", "0.02")


def test_essai_agent_proverbe_absent(copie, portefeuilles_dotes, cle_enregistree, double):
    taiseux = lambda corps, _: message(texte("C'est fait."))
    code, sortie = lancer_kit_agent(copie, double([PAYER, taiseux]), "essai", "--agent")
    assert code == 1
    assert lignes(sortie)[-1] == "ÉCHEC : le proverbe livré ne figure pas dans la réponse de l'agent."


def test_essai_agent_sans_achat(copie, portefeuilles_dotes, cle_enregistree, double):
    code, sortie = lancer_kit_agent(copie, double([lambda corps, _: message(texte("Non."))]), "essai", "--agent")
    assert code == 1 and lignes(sortie)[-1] == "ÉCHEC : l'agent n'a rien acheté."


def test_essai_agent_solde_insuffisant(copie, cle_enregistree, double):
    portefeuilles.creer("acheteur")
    portefeuilles.creer("vendeur")
    refuse = lambda corps, _: message(texte("Le paiement a été refusé."))
    code, sortie = lancer_kit_agent(copie, double([PAYER, refuse]), "essai", "--agent")
    assert code == 1
    assert lignes(sortie)[-1] == "ÉCHEC : solde insuffisant (invalid_exact_evm_insufficient_balance)"


def test_essai_agent_cagnotte_epuisee(copie, portefeuilles_dotes, cle_enregistree, double):
    # Le message de la cagnotte dit déjà quoi faire : aucune invitation à relancer avec --detail.
    epuisee = erreur_du_fournisseur("billing_error", "There is an issue with your billing.")
    code, sortie = lancer_kit_agent(copie, double([lambda _corps, _: (402, epuisee)]), "essai", "--agent")
    assert code == 1
    assert lignes(sortie)[-1] == CAGNOTTE.replace("ÉCHEC : ", "ÉCHEC : l'agent n'a pas fini sa mission : ", 1)
    assert "--detail" not in sortie and "Que faire" not in sortie
    assert "Traceback" not in sortie


def test_essai_agent_sans_cle(copie, portefeuilles_dotes, double):
    le_double = double(ACHAT)
    code, sortie = lancer_kit_agent(copie, le_double, "essai", "--agent")
    assert code == 1 and lignes(sortie)[-1] == "ÉCHEC : aucune clé du modèle sur cette machine, et l'agent en a besoin."
    assert le_double.requetes == []


# --- Ce que l'essai compare ------------------------------------------------------------


def test_le_contenu_figure_dans_la_reponse():
    livre = json.dumps({"proverbe": "L'autorisation expire, la trace demeure."})
    assert mission.figure(livre, "Voici : « l’autorisation expire,  la trace demeure ». Dépensé : 0.01 LOCAL.")
    assert not mission.figure(livre, "Voici : « l'autorisation expire ».")
    assert mission.figure("texte brut", "un TEXTE BRUT, cité")


def test_la_trace_d_agent_est_anonyme(copie, services, cle_enregistree, double):
    dossier = str(traces.dossier_personnel())
    code, sortie = lancer_kit_agent(copie, double([lambda corps, _: message(texte(f"Rangé dans {dossier}/x."))]),
                                    "agent", f"Range le fichier dans {dossier}/x.")
    assert code == 0, sortie
    (trace,) = lire_traces(copie, "agents")
    assert trace["mission"] == "Range le fichier dans ~/x." and trace["reponse"] == "Rangé dans ~/x."
