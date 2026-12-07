# podiatrix-packs

Ce dépôt public construit la **carte du secteur** de Podiatrix : une application Android hors ligne qui
calcule l'ordre des visites à domicile d'une podologue autour d'Étampes (Essonne). L'application
télécharge ce pack une seule fois, puis cherche les adresses, calcule les temps de trajet et affiche la
carte sans aucune connexion.

Le dépôt ne contient et ne publie **que des données ouvertes** (Base Adresse Nationale, OpenStreetMap),
**jamais de donnée personnelle**. L'étendue d'un pack est un département entier plus une bande de
15 km : elle n'est jamais centrée sur un cabinet, dont l'emplacement serait alors publié.

## Les packs publiés

| Tag | Contenu |
| --- | --- |
| [`pack-91`](../../releases/tag/pack-91) | Essonne (limite OSM `admin_level=6`, `ref:INSEE=91`) élargie de 15 km, calculée en Lambert-93 |
| [`pack-91-mini`](../../releases/tag/pack-91-mini) | Graphe et adresses dans un carré d'environ 10 km autour d'Étampes, pour les tests de l'app |

Chaque tag est **déplacé à chaque reconstruction**, et les fichiers de la release sont à plat :
`https://github.com/vomnes/podiatrix-packs/releases/download/pack-91/manifest.json`, puis le
fichier à télécharger de chaque entrée du manifeste (`download.name`). Pour alléger le téléchargement,
ce fichier est la version gzip (`ban.sqlite.gz`, `graph.bin.gz`) quand elle fait gagner au moins 10 % ;
les tuiles, déjà compressées, sont publiées telles quelles. L'app vérifie le sha256 du fichier
téléchargé, le décompresse, puis vérifie le sha256 du fichier installé.

| Fichier | Contenu |
| --- | --- |
| `manifest.json` | version de format (1), secteur, étendue, date, sources et licences, taille et sha256 de chaque fichier, chiffres et résultats des contrôles |
| `ban.sqlite` | table `address(id, numero, suffixe, voie, code_postal, commune, lat, lon)`, lieux-dits compris (numéro vide), et table FTS5 `address_fts(text)` sur le texte normalisé ([`pack/normalize.py`](pack/normalize.py)) |
| `graph.bin` | graphe routier pour voitures, arêtes orientées, non simplifié, plus grande composante fortement connexe (format décrit dans [`pack/graph.py`](pack/graph.py)) |
| `map.mbtiles`, `map.pmtiles` | carte vectorielle (Planetiler, profil OpenMapTiles), couches `transportation`, `transportation_name`, `water`, `waterway`, `place`, `landcover`, zoom ≤ 14 par défaut (option `--max-zoom`) ; les deux formats servent à un essai dans l'app, un seul sera gardé |
| `extent.geojson` | le contour de l'étendue |

## Construction

Le workflow [`pack.yml`](.github/workflows/pack.yml) se lance à la main (onglet *Actions* →
*Pack* → *Run workflow*). Il fait les étapes suivantes :

1. télécharge les extraits OSM Geofabrik « ile-de-france » et « centre », trouvés dans
   `index-v1-nogeom.json`, et les adresses et lieux-dits BAN des départements 91, 28, 45, 75, 77, 78,
   92, 93 et 94 ;
2. fusionne les extraits OSM avec `osmium`, calcule l'étendue et la découpe ;
3. construit `graph.bin`, `ban.sqlite` et les tuiles ;
4. passe les **contrôles qualité** : un pack qui en échoue un n'est pas publié ;
5. publie `pack-91` et `pack-91-mini`, avec dans les notes de release et le résumé du job la taille de
   chaque fichier, le nombre d'adresses, de nœuds et d'arêtes, les contrôles et la durée.

Les secteurs sont décrits dans [`sectors/`](sectors/) (91 pour l'instant).

### Contrôles qualité

| Contrôle | Seuil (première valeur, à recalibrer) |
| --- | --- |
| Étendue entièrement dans les extraits régionaux, aucun autre département ne la touche | — |
| Graphe : la composante gardée contient au moins 95 % des nœuds | ≥ 95 % |
| Graphe : aucun temps nul ou absurde | pas de temps nul, rien au-delà de 1 h par segment ni de 200 km/h |
| Graphe : part de sens uniques plausible | 2 % à 40 % des arêtes |
| Temps de trajet comparés à OSRM (profil voiture, MLD) sur le même extrait, 300 paires d'adresses du 91 au hasard | médiane du rapport (nos temps / OSRM) entre 0,8 et 1,25 |
| Chaque ligne BAN du département est dans `ban.sqlite` | toutes |
| 200 adresses au hasard, cherchées par leur propre texte, sortent en premier | toutes |

### En local

```sh
sudo apt-get install osmium-tool
pip install -r requirements.txt
python -m pytest -q tests        # tests et construction d'un secteur fictif, hors ligne
python -m pack.build --sector sectors/91.json --work work --out out --mini-out out-mini \
  --skip-tiles --skip-osrm       # pack réel sans tuiles ni comparaison OSRM
```

Options utiles :
- `--planetiler planetiler.jar` : construit les tuiles (Java 21) ; `--skip-tiles` les saute.
- `--max-zoom 13` : tuiles jusqu'au zoom 13 au lieu de 14 (de 10 à 14). Fichier bien plus léger ;
  les tuiles perdent surtout les voies de service et les chemins. La carte zoome quand même plus loin sur le
  téléphone, en étirant les dernières tuiles. Le choix se fait sur le téléphone (M0 b).
- `--buffer-km 5` : largeur de la bande autour du département, de 0 à 30 km (15 par défaut, dans
  `sectors/91.json`). Une bande plus étroite allège les trois fichiers ; la zone reste un
  département entier plus une bande, jamais centrée sur un cabinet.
- `--skip-osrm` : saute la comparaison avec OSRM (Docker).

Ce qu'il faut publier est dans `out/download/` (et `out-mini/download/` pour le pack mini) :
`manifest.json` et un fichier par entrée, à déposer tels quels dans la release `pack-91`
(et `pack-91-mini`), par exemple avec `gh release upload pack-91 out/download/* --clobber`.
Le rapport (`report.md`) donne pour chaque fichier sa taille sur le téléphone et sa taille à
télécharger.

## Licences

| Données | Licence | Attribution à afficher |
| --- | --- | --- |
| `graph.bin` (routes OpenStreetMap) | [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/) | « © OpenStreetMap contributors » |
| `map.mbtiles`, `map.pmtiles` (données OpenStreetMap) | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) | « © OpenStreetMap contributors » |
| Schéma des tuiles | [OpenMapTiles](https://github.com/openmaptiles/openmaptiles) (schéma sous CC-BY 4.0) | « © OpenMapTiles » |
| `ban.sqlite` (Base Adresse Nationale) | [Licence Ouverte / Etalab 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/) | « Base Adresse Nationale (adresse.data.gouv.fr) » |

Le graphe et les tuiles sont des bases de données dérivées d'OpenStreetMap : elles sont publiées sous
ODbL, avec l'attribution « © OpenStreetMap contributors ». La carte de l'application affiche toujours
« © OpenMapTiles © OpenStreetMap ».
