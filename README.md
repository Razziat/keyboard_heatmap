# Keyboard Heatmap

Petit logiciel local-first pour mesurer l'utilisation du clavier, afficher une
heatmap QWERTY US et proposer des pistes d'amelioration de layout.

## Lancer depuis WSL

```bash
make dev
```

Puis ouvrir :

```text
http://localhost:8765
```

Si tu veux tester l'interface sans lancer le collector Windows :

```bash
make dev-no-collector
```

## Architecture

```text
keyboard_heatmap/
  keyboard_heatmap/          # serveur local, stockage, stats
    static/                  # dashboard web
  collectors/
    windows_collector.py     # hook clavier Windows, lance depuis WSL
  layouts/
    qwerty_us.json           # clavier physique affiche par l'UI par defaut
    azerty.json              # layout garde pour comparaison future
  data/
    keyboard_heatmap.sqlite  # cree automatiquement, ignore par git
```

Le serveur ne stocke pas le texte tape. Il agrege les evenements par minute :
touche physique, caractere produit, modifiers et profil actif.

## Profils

Les profils disponibles par defaut :

- `default`
- `dev`
- `text`
- `terminal`
- `gaming`

Le dashboard permet de changer le profil actif. Le collector envoie les
evenements au serveur, qui les classe dans le profil courant.

## Heatmap et transitions

La heatmap a deux modes :

- `Touches` : chaque touche recoit sa propre couleur.
- `Zones` : une couche continue diffuse les points chauds autour des touches,
  comme une carte de chaleur sportive.

Tu peux aussi cliquer sur une touche pour explorer les probabilites `N+1`.
L'outil affiche alors les touches les plus probables juste apres celle
selectionnee, et le clavier se recolore selon ces probabilites.

Les transitions sont agregees localement sous la forme :

```text
touche_actuelle -> touche_suivante -> compteur
```

Une transition est prise en compte uniquement si les deux frappes sont proches
dans le temps, afin d'eviter de relier deux actions sans rapport.

## Collector Windows

Le script principal se lance depuis WSL. Quand il detecte WSL, il tente de
demarrer automatiquement `collectors/windows_collector.py` avec Python Windows
via `py.exe` ou `python.exe`.

Si Python Windows n'est pas installe, le serveur et l'UI marchent quand meme.
Tu peux alors installer Python cote Windows ou lancer sans collector avec :

```bash
make dev-no-collector
```

## Si la heatmap reste a zero

Le dashboard affiche maintenant le statut du collector sous le titre.

- `Collector actif` : la capture clavier tourne.
- `Collector arrete` : regarde `data/windows_collector.log`.
- `Collector desactive` : l'app a ete lancee avec `--no-collector`.

Apres une mise a jour du code, pense a arreter l'ancien serveur avec `Ctrl+C`,
puis relance :

```bash
make dev
```
