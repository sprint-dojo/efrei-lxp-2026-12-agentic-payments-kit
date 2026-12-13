# Agentic Payments

Ce dépôt est le kit de démarrage de la semaine Agentic Payments, à l'EFREI : le socle commun sur lequel chaque équipe fait aboutir des paiements entre un acheteur et un vendeur, sur un réseau local puis sur un réseau de test, sans aucun fonds réel. Le kit fournit une commande unique, un contrôle de l'installation, un acheteur, un vendeur et un agent d'exemple, des clés rangées hors du dépôt et des traces qu'il écrit seul.

## Démarrer

Il faut deux outils sur la machine : git et uv. Clone le dépôt dans ton dossier personnel, hors d'un dossier synchronisé (OneDrive, iCloud), puis, depuis le dossier du dépôt :

```
uv run kit installer
uv run kit portefeuille creer acheteur
uv run kit portefeuille creer vendeur
uv run kit portefeuille doter acheteur 5 --reseau local
uv run kit controle
uv run kit essai
```

`installer` télécharge la bonne version de Python et les dépendances du kit. Il ne demande rien, et se relance sans risque. Les trois commandes `portefeuille` créent tes deux portefeuilles de test et dotent l'acheteur de 5 jetons sur le réseau local (voir plus bas). `controle` vérifie l'installation point par point ; chaque ligne en échec dit quoi faire, et la dernière ligne est `RÉUSSITE` ou `ÉCHEC`. Avec `--hors-ligne`, il ne sort pas de la machine. `essai` joue un paiement entier, de l'acheteur au vendeur, et finit par `RÉUSSITE` ou par `ÉCHEC` et sa cause.

`uv run kit` seul affiche la liste des commandes. Chaque commande rend le code 0 quand tout va bien, 1 sinon ; `--detail` montre le détail d'une erreur inattendue. Tout passe par `uv run` : pas d'environnement virtuel à activer, pas de `pip`.

Windows sur processeur ARM (un Snapdragon, par exemple) : si `installer` échoue, tape `setx UV_PYTHON_ARCH x86_64`, ouvre un nouveau terminal et relance `uv run kit installer` ; uv prend alors un Python x86_64, que Windows émule (il faut uv 0.12.22 ou plus récent). Cette parade n'a pas encore été essayée sur une telle machine.

Les autres commandes :

- `uv run kit portefeuille adresse <rôle>` affiche l'adresse du portefeuille `acheteur` ou `vendeur` ; `uv run kit portefeuille solde <rôle>` son solde, sur le réseau choisi.
- `uv run kit facilitator` lance le facilitator de poche du réseau local, et `uv run kit vendeur` le vendeur de ton équipe, chacun dans son terminal, jusqu'à Ctrl+C. `uv run kit payer http://127.0.0.1:4021/proverbe` demande alors la route payante du vendeur, la paie, et affiche la réponse et le reçu. `essai` fait les trois d'un coup, puis arrête ce qu'il a lancé.
- `uv run kit cle` enregistre ou remplace la clé du modèle. Colle-la dans le terminal : rien ne s'affiche, c'est normal. Elle se range dans ton dossier personnel (`.agentic-payments/cle`), hors du dépôt : elle ne peut pas partir dans un commit. Seul l'agent s'en sert.
- `uv run kit agent "<mission>"` confie une mission à l'agent de ton équipe, et `uv run kit essai --agent` joue la boucle de paiement par l'agent (voir « Ton agent », plus bas).
- `uv run kit pousser` envoie tes traces vers le dépôt de ton équipe (voir plus bas).

`--reseau <nom>` choisit le réseau d'une commande ; sans lui, c'est celui de `equipe/reglages.toml`. Le kit en connaît deux, `local` et `base-sepolia` (voir « Le réseau local » et « Le réseau de test », plus bas), et refuse tout autre nom.

Les tests du kit se lancent par `uv run pytest`. Ils ne touchent ni au réseau ni au modèle.

Pas de git sur ta machine ? Télécharge l'archive ZIP du dépôt : le kit tourne aussi depuis un dossier qui n'est pas un dépôt git.

## Le dépôt de ton équipe

Quand les équipes sont formées, chacune a son dépôt privé, dans la même organisation que ce dépôt-ci : `efrei-lxp-2026-12-agentic-payments-equipe-N`, où N est le numéro de ton équipe. Accepte l'invitation, clone ce dépôt à côté du premier, puis, depuis son dossier :

```
uv run kit installer
uv run kit portefeuille doter acheteur 5 --reseau local
uv run kit controle
```

La ligne « équipe » du contrôle dit alors `equipe-N`. Tes portefeuilles et la clé du modèle suivent, puisqu'ils sont rangés dans ton dossier personnel. Le registre du réseau local, lui, est propre à chaque dossier, dans `local/` : d'où la nouvelle dotation de l'acheteur. Désormais, tu travailles dans ce dépôt-là.

## Ton portefeuille de test

Un portefeuille, c'est une clé privée et l'adresse qui en découle. La clé signe les autorisations de paiement : qui l'a peut dépenser ce que le portefeuille contient. L'adresse, elle, est publique : elle se donne à qui doit te payer, se colle dans un message, s'écrit dans un fichier. Elle commence par `0x`, suivie de quarante chiffres et lettres de `a` à `f`.

`uv run kit portefeuille creer <rôle>` tire une clé au hasard sur ta machine et affiche l'adresse. La clé se range dans ton dossier personnel, dans `.agentic-payments/portefeuilles/`, hors du dépôt : même un `git add .` ne peut pas l'emporter dans un commit. Le kit ne l'affiche jamais, ne l'écrit dans aucune trace, et n'écrase jamais un portefeuille existant. `uv run kit controle` vérifie qu'elle n'est recopiée dans aucun fichier du dépôt.

Elle est rangée en clair, lisible de ton seul compte. C'est un choix de simplicité, qui ne vaut que parce que ces jetons n'ont aucune valeur : un portefeuille qui garderait de vrais fonds se protège autrement.

Pour la même raison, aucune commande n'importe une clé existante. N'apporte jamais ici un portefeuille personnel, ni sa clé, ni sa phrase de récupération : ce que tu écris dans ce dépôt peut finir dans un commit, et un portefeuille personnel n'a rien à faire dans un kit de test. Les deux portefeuilles du kit suffisent.

## Le réseau local

Le réseau local est le réseau de poche du kit : il tient sur ta machine et ne demande aucune connexion. Son jeton, `LOCAL`, a six décimales comme l'USDC. Il se présente au protocole x402 sous l'identifiant `eip155:402402`, qu'aucun réseau public ne porte : une autorisation signée pour lui ne vaut nulle part ailleurs.

Le facilitator de poche y tient le rôle du facilitator public. Il vérifie l'autorisation signée avec la bibliothèque x402, comme sur un réseau de test : même signature, mêmes contrôles, mêmes refus. Puis il la règle en écrivant dans `local/registre.json` au lieu d'une chaîne. Ce fichier se lit : les soldes par adresse, en jetons, et les autorisations déjà réglées. Supprime-le pour repartir de zéro, puis dote de nouveau l'acheteur. Il n'est jamais versionné.

Le prix de la route payante, le port du vendeur et l'adresse du facilitator sont dans `equipe/reglages.toml` : en changer ne demande aucune ligne de code. Au-delà d'un dollar par paiement, l'acheteur refuse de payer : c'est le plafond que la bibliothèque x402 pose par défaut, et le kit n'y touche pas.

## Le réseau de test

Un réseau de test est une vraie chaîne publique, tenue par des machines du monde entier comme un réseau principal, mais dont les jetons n'ont aucune valeur : ils se donnent gratuitement, ne s'échangent contre rien et ne s'achètent nulle part. On y essaie tout ce qu'on veut sans rien risquer. Le kit en connaît un, `base-sepolia`, le réseau de test de Base. Son jeton est un USDC de test, à six décimales, comme le jeton du réseau local.

Le même paiement que sur le réseau local s'y joue d'une commande :

```
uv run kit portefeuille solde acheteur --reseau base-sepolia
uv run kit controle --reseau base-sepolia
uv run kit essai --reseau base-sepolia
```

Le code de l'acheteur et du vendeur ne change pas d'une ligne. Ce qui change est dans `equipe/reglages.toml`, rubrique `[reseaux.base-sepolia]` : le facilitator public, `https://x402.org/facilitator`, gratuit et sans clé, qui ne sert que des réseaux de test ; et le point d'accès au réseau, `https://sepolia.base.org`, où le kit lit les soldes et les transactions. Le vendeur tourne toujours sur ta machine, sur 127.0.0.1.

**Doter ton portefeuille.** Sur le réseau de test, le kit ne crédite rien : les jetons viennent d'un faucet, un service public qui en donne à qui les demande. `uv run kit portefeuille doter acheteur --reseau base-sepolia` affiche la marche à suivre et l'adresse à coller. En bref : ouvre `https://faucet.circle.com` dans ton navigateur, choisis le jeton USDC et le réseau Base Sepolia, colle l'adresse de ton acheteur, valide. Le faucet décide de ce qu'il donne et du temps à attendre entre deux demandes ; il ne demande ni compte ni mot de passe. Puis vérifie avec `uv run kit portefeuille solde acheteur --reseau base-sepolia`. Seul l'acheteur a besoin d'être doté : le vendeur reçoit.

**Aucun autre jeton.** Sur une chaîne, toute transaction paie des frais, dans le jeton propre au réseau. Ici, ton acheteur n'envoie pourtant aucune transaction : il signe une autorisation, un message qui dit « je permets de transférer tant d'USDC à telle adresse, avant telle heure ». Le vendeur la confie au facilitator, et c'est le facilitator qui soumet la transaction au réseau et qui en paie les frais. Ni l'acheteur ni le vendeur n'ont donc besoin d'autre chose que de l'USDC de test. Ne demande pas d'autre jeton au faucet : il ne servirait à rien.

**Retrouver ton paiement.** Un explorateur est un site qui montre tout ce qui se passe sur une chaîne : chaque transaction, chaque adresse, chaque solde. Rien n'y est caché, c'est le principe d'une chaîne publique. Celui du réseau de test est `https://sepolia.basescan.org`. `uv run kit essai --reseau base-sepolia` affiche le lien vers la transaction de son paiement ; tu peux aussi coller dans la recherche de l'explorateur l'adresse de ton portefeuille, ou l'empreinte d'une transaction (`0x` suivi de soixante-quatre caractères) lue dans une trace. Tu y verras que la transaction a été envoyée par le facilitator, pas par ton acheteur, et qu'elle transfère l'USDC de test de l'acheteur au vendeur.

**Quand le réseau fait attendre.** D'ordinaire, la transaction entre dans un bloc en quelques secondes. L'essai attend que la transaction soit dans un bloc, puis que les soldes aient bougé, une minute au plus ; au-delà, il le dit et te donne le lien de l'explorateur, où elle finira par apparaître. Si le facilitator, le point d'accès ou le faucet ne répondent pas, c'est souvent le réseau de la salle qui les filtre : `uv run kit controle --reseau base-sepolia` dit lequel ne répond pas. Un partage de connexion depuis un téléphone règle souvent la question. Et en attendant, `--reseau local` marche sans connexion : tout ce que tu écris pour le réseau local servira tel quel sur le réseau de test.

## Ton agent

Un agent, ici, c'est un modèle de langage à qui ton code prête des outils. Tu lui confies une mission, en une phrase. Il répond par du texte, ou en demandant un outil ; `equipe/agent.py` exécute l'outil, lui rend le résultat, et recommence, jusqu'à ce que le modèle réponde sans rien demander : la mission est finie. Le modèle n'exécute rien lui-même : il demande, et le code de ton équipe fait.

```
uv run kit cle
uv run kit essai --agent
```

La clé du modèle est celle de ton équipe : l'animateur la remet à l'équipe, dans son salon privé. `cle` l'enregistre sur ta machine ; `uv run kit controle` dit ensuite si elle est présente. `essai --agent` lance le vendeur et, sur le réseau local, le facilitator de poche ; il donne à l'agent la mission d'obtenir un proverbe du vendeur, puis vérifie qu'un paiement et un seul a été réglé et que le proverbe livré figure dans la réponse de l'agent. Il finit par `RÉUSSITE` ou par `ÉCHEC` et sa cause. Il marche aussi avec `--reseau base-sepolia`.

Pour confier à l'agent une mission de ton choix, lance `uv run kit facilitator` et `uv run kit vendeur`, chacun dans son terminal, puis, dans un troisième :

```
uv run kit agent "Dis-moi combien coûte le proverbe du vendeur, à l'adresse http://127.0.0.1:4021/proverbe, et à qui irait le paiement."
```

La commande affiche chaque outil demandé et son résultat, en une ligne, puis la réponse du modèle et un bilan. Par exemple :

```
Mission confiée à l'agent, modèle claude-haiku-5-5, réseau local
  consulter http://127.0.0.1:4021/proverbe → {"code": 402, "prix": "0.01", "jeton": "LOCAL", "reseau": "eip155:402402", "destinataire": "0xCB464F17206E3231d2e5ed…
Réponse de l'agent :
  Le proverbe du vendeur coûte 0,01 jeton LOCAL, sur le réseau eip155:402402. Le paiement irait à l'adresse 0xCB464F17206E3231d2e5edd9D365d38888b712E8. Je n'ai rien payé : j'ai seulement consulté la ressource, qui a répondu par un code 402 (paiement requis).
Bilan : 2 requêtes au modèle, 1836 jetons d'entrée et 251 de sortie ; aucun achat, rien payé.
```

**Ce qu'il peut faire.** Il a deux outils. `consulter` demande une ressource sans jamais payer : il rend le code de la réponse, le contenu si elle est gratuite et, devant un 402, ce que le vendeur attend : prix, jeton, réseau, destinataire. `payer` appelle la fonction `payer` de `equipe/acheteur.py`, celle de `uv run kit payer`, avec le portefeuille acheteur : il rend le statut, le contenu livré, le montant payé et, si l'achat n'aboutit pas, le motif. C'est le modèle qui choisit l'outil, l'adresse, et le moment de s'arrêter. Son invite, le texte qu'il lit avant chaque mission, et la description de ses outils sont en tête de `equipe/agent.py` : à ton équipe de les faire évoluer.

**Ce qu'il ne peut pas faire.** Rien d'autre que ses deux outils : il ne lit pas tes fichiers, ne lance aucune commande, ne voit ni la clé du modèle ni celle de ton portefeuille. Il ne se souvient de rien d'une mission à l'autre. Il paie avec le portefeuille acheteur, sur le réseau choisi, et pas au-delà de son solde ; au-delà d'un dollar par paiement, l'acheteur refuse, comme pour `uv run kit payer`. Deux bornes, enfin, arrêtent une mission : `tours_max`, le nombre de requêtes au modèle, et `jetons_de_sortie_max`, ce que le modèle écrit par requête. `uv run kit agent` finit alors par `ÉCHEC : limite atteinte`, et dit laquelle.

**Ce que coûte une mission.** Chaque requête au modèle se paie, sur la cagnotte de ton équipe ; les paiements de l'agent, eux, se font en jetons de test, sans valeur. Le fournisseur facture des jetons d'un autre genre : des morceaux de texte, ceux que le modèle lit (jetons d'entrée) et ceux qu'il écrit (jetons de sortie, sa réflexion comprise). À chaque requête, le modèle relit toute la conversation, invite, outils, mission et résultats déjà rendus : une mission coûte donc plus que son nombre de tours ne le laisse croire. La mission de `essai --agent` prend trois requêtes, environ 3 300 jetons d'entrée et 400 de sortie. Avec `claude-haiku-5-5`, au tarif public lu le 7 décembre 2026 (0,10 dollar le million de jetons d'entrée, 0,50 dollar le million de jetons de sortie), cela fait environ 0,0005 dollar la mission, cinq centimes de dollar les cent missions. Le bilan de chaque commande donne ses requêtes et ses jetons ; la trace d'agent les détaille requête par requête.

**Où se règle le modèle.** Dans `equipe/reglages.toml`, rubrique `[agent]` : `modele`, le modèle de langage, `claude-haiku-5-5` à la livraison, le moins cher du fournisseur qui sache appeler des outils ; `tours_max`, 8 ; `jetons_de_sortie_max`, 1 000. Un modèle plus grand coûte plus cher par jeton. Un nom que le fournisseur ne connaît pas, la commande le dit.

**Pourquoi la clé ne quitte jamais ton dossier personnel.** Qui a la clé du modèle fait des requêtes que ton équipe paie. Elle se range dans `.agentic-payments/cle`, hors du dépôt : aucun commit, aucun `git push` ne peut l'emporter, et des robots lisent les dépôts publics pour y chercher justement des clés. Le kit la lit par `kit/cle.py` et ne la met que dans l'en-tête des requêtes au fournisseur, à l'adresse écrite en dur dans `kit/modele.py`. Il ne la met dans aucune variable d'environnement, qu'hériterait tout programme lancé du même terminal, ni dans une trace, ni dans une sortie. Ne la colle donc nulle part ailleurs : ni dans un fichier du dépôt, ni dans le code de `equipe/agent.py`, ni dans un autre message.

## La cagnotte de ton équipe

Chaque équipe a sa propre clé du modèle, et cette clé a un plafond de dépense : c'est la cagnotte de ton équipe. L'animateur la tient chez le fournisseur du modèle, hors du dépôt. Toutes les requêtes de l'agent y puisent, depuis toutes les machines de l'équipe.

La ligne de bilan de `uv run kit agent` dit ce qu'une mission a consommé : les requêtes au modèle, les jetons d'entrée et de sortie. Le prix d'un jeton dépend du modèle : changer `modele` dans la rubrique `[agent]` de `equipe/reglages.toml` change le prix de chaque mission.

Quand le plafond est atteint, le fournisseur refuse toute requête, et `uv run kit agent` finit par :

```
ÉCHEC : le fournisseur du modèle refuse la requête : la cagnotte de ton équipe est épuisée ou plafonnée. Écris une demande de rallonge dans JOURNAL.md, sous « Demandes de rallonge », et préviens l'animateur.
```

Écris alors une ligne sous « Demandes de rallonge », dans `JOURNAL.md` : la date, ce que ton équipe a dépensé et à quoi, ce qu'elle demande. Puis préviens l'animateur, qui relève le plafond.

## Ce que le kit enregistre

Le kit garde une trace de ses exécutions, seul, sans que tu aies à y penser. Tout s'écrit dans le dossier `traces/` de ton dépôt. Le kit n'envoie ces traces nulle part : elles partent avec le reste de ton travail, à chaque `git push` ou `uv run kit pousser`.

**Trois commandes écrivent une trace** : `uv run kit payer` et `uv run kit essai`, une par exécution, dans `traces/paiements/` ; `uv run kit agent`, une par mission, dans `traces/agents/`, et une trace de paiement par achat de l'agent. `uv run kit essai --agent` écrit les deux. Les autres commandes n'écrivent aucune trace : ni `installer`, ni `controle`, ni `portefeuille`, ni `facilitator`, ni `vendeur`, ni `cle`, ni `pousser`. Le contrôle joue un essai, mais sur une copie du registre, sans rien dépenser et sans trace.

**Une trace par exécution.** Un fichier JSON dans un sous-dossier de `traces/`, rangé par jour, nommé par l'heure (en temps universel, UTC) et un suffixe tiré au hasard. Aucun fichier commun : plusieurs machines poussent leurs traces sans se gêner. La trace s'écrit même quand l'exécution échoue ou que tu l'interromps. Ses champs forment une liste fermée, et toute trace porte au moins ceux-ci :

| Champ | Contenu |
|---|---|
| `format` | la version du format de la trace |
| `horodatage` | la date et l'heure de l'exécution, en UTC |
| `equipe` | l'identifiant de `equipe.toml` |
| `etat` | l'empreinte de l'état de ton travail (voir plus bas) |
| `commit` | le commit git en cours ; vide hors d'un dépôt git |
| `duree_s` | la durée de l'exécution, en secondes |
| `erreur` | l'erreur, s'il y en a eu une |

**Une trace de paiement** porte ces champs communs, puis `evenements` : la liste des étapes de l'appel. Un appel qui aboutit en compte trois : `request`, la demande qui reçoit le 402 et le prix ; `payment`, la demande payée et ce que le protocole répond du règlement ; `delivery`, ce qui a été livré. Le kit les lit lui-même sur les échanges HTTP de l'acheteur. Chaque événement a les mêmes champs, aux noms anglais : c'est un format d'échange, que d'autres outils que le kit savent lire. Un champ sans objet pour un événement vaut `""`, ou `null` pour un nombre.

| Champ | Contenu |
|---|---|
| `ts` | l'instant de l'étape, en UTC, à la milliseconde |
| `event` | `request`, `payment` ou `delivery` |
| `call_id` | l'identifiant de l'appel, tiré au hasard par l'acheteur et transmis au vendeur dans l'en-tête `X-Call-Id` |
| `agent_id` | l'identifiant de ton équipe et le rôle, par exemple `accueil/acheteur`, ou `accueil/agent` pour un achat de l'agent ; jamais un nom |
| `payer`, `payee` | l'adresse qui paie, l'adresse qui reçoit |
| `resource` | l'adresse de la ressource demandée |
| `scheme` | le schéma de paiement du protocole : `exact` |
| `network` | l'identifiant du réseau : `eip155:402402` pour le réseau local, `eip155:84532` pour le réseau de test |
| `asset`, `amount` | le jeton et le montant, en unités lisibles : `LOCAL` ou `USDC`, `0.01` |
| `payment_status` | l'état du paiement, dans les termes du protocole : `payment_required` pour le 402, `success` pour un paiement réglé, sinon la raison du refus, telle que `invalid_exact_evm_insufficient_balance` |
| `tx_hash` | la transaction de règlement : sur le réseau de test, son empreinte, à retrouver sur l'explorateur ; sur le réseau local, l'identifiant que le registre lui donne |
| `http_status` | le code HTTP de la réponse |
| `delivery` | pour la livraison : `delivered`, `timeout` ou `error` |
| `latency_ms` | la durée de l'échange HTTP de l'étape, en millisecondes ; pour la livraison, la durée de l'appel entier |
| `response_sha256` | l'empreinte de la réponse livrée, pas la réponse elle-même |
| `detail` | une précision : la raison d'un refus, une erreur |

Ni la clé de ton portefeuille, ni la signature de l'autorisation, ni l'en-tête qui la porte n'entrent dans une trace, même quand un facilitator recopie la signature dans un message d'erreur. Les adresses des portefeuilles de test, si : un journal de paiements sans adresses ne prouverait rien, et une adresse ne porte aucun nom. Sur le réseau de test, elles sont de toute façon publiques, comme chaque transaction, sur l'explorateur.

**Une trace d'agent** porte les champs communs, puis ceux-ci. Le kit les relève lui-même, à chaque requête au modèle et à chaque achat de l'agent.

| Champ | Contenu |
|---|---|
| `modele` | le modèle de la rubrique `[agent]` de `equipe/reglages.toml` |
| `mission` | la mission, telle que tu l'as donnée |
| `tours` | la liste des réponses du modèle, une par requête, chacune avec ses champs : |
| `tours[].outils` | les outils que le modèle a demandés dans cette réponse : pour chacun, `nom`, `adresse`, et `statut`, ce que l'outil lui a rendu : pour `payer`, son statut (`paye`, `gratuit`, `refuse`, `erreur`) ; pour `consulter`, le code HTTP (`402`, `200`, `404`…) ; `erreur` si l'outil a échoué ; vide si le résultat ne lui a jamais été rendu |
| `tours[].jetons_entree`, `tours[].jetons_sortie` | les jetons que le fournisseur a comptés pour cette requête |
| `tours[].duree_s` | la durée de la requête, en secondes |
| `reponse` | le dernier texte du modèle |
| `statut` | `termine` si le modèle a répondu sans rien demander, `limite` si une borne l'a arrêté, `erreur` sinon ; le champ commun `erreur` dit alors pourquoi |
| `jetons_entree`, `jetons_sortie` | les totaux de la mission |
| `call_ids` | les `call_id` des achats de l'agent : chacun renvoie à la trace de paiement de l'achat, dans `traces/paiements/` |

Ni la clé du modèle, ni l'invite, ni le texte que les outils rendent au modèle, ni aucune signature n'entrent dans une trace d'agent. `mission` et `reponse` sont du texte libre : le kit les nettoie comme le reste (voir plus bas), et la même limite vaut.

**L'état de ton travail.** Une copie de tout le dossier `equipe/`, sous-dossiers compris, dans `traces/etats/<empreinte>/`. Sont laissés de côté les fichiers et dossiers dont le nom commence par un point, `__pycache__`, `node_modules`, les liens, et ce qui n'est pas du texte, comme une image. L'empreinte résume le contenu de ces fichiers : tant qu'ils ne changent pas, rien n'est recopié. Chaque version de ton travail est ainsi gardée, que tu aies fait un commit ou non.

**Rien qui porte un nom, aucun secret.** Aucune trace ne contient ton nom d'utilisateur, le nom de ta machine, l'auteur des commits, ni rien qui te reconnaisse d'une exécution à l'autre. Avant toute écriture, le kit remplace le chemin de ton dossier personnel par `~`, ton nom d'utilisateur par `<utilisateur>`, et tout ce qui a la forme d'une clé par `<clé>`.

Une limite : le texte libre. Ce que tu écris dans ton code est recopié tel quel, et aucune machine ne sait y reconnaître un prénom. La règle est donc simple : on signe en équipe, jamais d'un prénom. L'historique git, lui, porte l'auteur de chaque commit ; il appartient aux membres de l'équipe et n'entre pas dans les traces.

**Jusqu'à l'animateur.** `uv run kit controle` signale les traces pas encore poussées, sans jamais échouer pour cela. `uv run kit pousser` les envoie en une commande : il enregistre `traces/` seul dans un commit, récupère le travail des coéquipiers, puis pousse, et recommence si un coéquipier a poussé entre-temps. Il ne force jamais, et ne touche à aucun autre fichier.

**À quoi cela sert.** Pendant la semaine, à retrouver une erreur sans avoir pensé à faire une capture, et à comparer ton travail d'un jour à l'autre. L'animateur collecte, dans chaque dépôt d'équipe, `traces/`, `JOURNAL.md` (une phrase par jour, signée de l'équipe) et `equipe.toml`, pour documenter le travail de l'équipe, sans nom d'étudiant. Ne supprime pas `traces/` : pousse-le avec le reste.

## Ensuite

Les correctifs et les nouveautés du kit arrivent dans `kit/`, par un simple `git pull`. Ils ne touchent ni à `equipe/`, ni à `equipe.toml`, ni à ce fichier, ni à `JOURNAL.md` : ceux-là sont à ton équipe. En retour, ne modifie pas `kit/`.

D'autres dossiers arrivent aussi pendant la semaine, à côté de `kit/` : l'animateur les pousse dans le dépôt de chaque équipe, et tu les reçois par le même `git pull`. Le README de chacun dit quoi en faire.

## À vous

### Notre service

*Ce que vend votre vendeur, à quelle adresse et à quel prix, et à qui il peut servir.*

### Notre agent

*La mission que vous confiez à votre agent, ses outils, et ce que vous avez changé dans `equipe/agent.py`.*

### Ce que coûte une mission

*Pour une mission type, ce que dit la ligne de bilan de `uv run kit agent` : requêtes au modèle, jetons d'entrée et de sortie, montant payé.*

### Rejouer notre démonstration

*Les commandes, dans l'ordre, qui rejouent votre démonstration depuis un clone neuf de ce dépôt, et ce qu'elles doivent afficher.*
