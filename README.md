# 🎬 Cinema Nostalgia — Home Assistant Integration

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/Arthur31/ha-cinema-nostalgia)](https://github.com/Arthur31/ha-cinema-nostalgia/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Cinema Nostalgia** est une intégration Home Assistant (distribuée via HACS) qui vous propose chaque jour un film marquant sorti **au cinéma en France exactement la même semaine de l'année**, entre **1990 et l'année écoulée**.

Aucune clé API TMDB n’est requise côté utilisateur. L'intégration s'appuie sur une base SQLite légère pré-compilée et publiée automatiquement dans les *GitHub Releases* du projet.

---

## ✨ Fonctionnalités

* **Ancrage sur le mercredi cinéma français :** Chaque mercredi, l'intégration identifie la semaine cinéma en cours et pioche **7 films** (un par jour du mercredi au mardi, d’années différentes lorsque la sélection le permet) parmi les meilleures sorties salles historiques de cette semaine précise.
* **Algorithme de classement hybride (Pop-Culture & Cinéma FR) :** Combine le volume de votes, les recettes box-office, la note moyenne et une pondération francophone afin d'équilibrer blockbusters internationaux, grands films d'animation et classiques français, tout en écartant les ressorties et les courts-métrages.
* **Zéro configuration API :** Téléchargement et mise à jour automatiques de la base SQLite compressée (~1,5 Mo) depuis GitHub Releases.
* **Films déjà vus** via les actions Home Assistant `mark_seen`, `repick_today` et `reset_seen`.
* **Radarr en option** : les huit capteurs indiquent la présence du film dans Radarr. L’action `add_to_radarr` peut demander un film à partir de son identifiant TMDB.

## Mise à jour de la base

Le workflow GitHub Actions s’exécute le 1er janvier et le 1er juillet à 04:00 UTC, ou à la demande. Il construit les années demandées et publie le fichier `movies.db.gz` dans une release versionnée. Home Assistant vérifie chaque semaine si une nouvelle base est disponible.

## 📦 Installation

### Via HACS (Recommandé)

1. Ouvrez **HACS** dans Home Assistant.
2. Cliquez sur le menu `⋮` en haut à droite → **Dépôts personnalisés** (*Custom repositories*).
3. Ajoutez l'URL `https://github.com/Arthur31/ha-cinema-nostalgia` avec la catégorie **Intégration** (*Integration*).
4. Recherchez **Cinema Nostalgia** dans HACS et cliquez sur **Télécharger**.
5. **Redémarrez Home Assistant.**

### Installation manuelle

Copiez le dossier `custom_components/cinema_nostalgia` dans le répertoire `/config/custom_components/` de votre installation Home Assistant, puis redémarrez Home Assistant.

---

## ⚙️ Configuration

1. Allez dans **Paramètres** → **Appareils et services** → **+ Ajouter une intégration**.
2. Recherchez **Cinema Nostalgia**.
3. Renseignez les paramètres :
   * **Score de notoriété minimum** *(défaut : `13.0`)* : Curseur ajustable de `10.0` (large sélection cinéphile) à `22.0` (uniquement les plus gros blockbusters). Modifiable à tout moment via le bouton *Configurer* de l'intégration.
   * **URL Radarr & Clé API Radarr** *(optionnel)* : Ex. `http://192.168.1.50:7878`. Si renseignés, un second écran vous proposera automatiquement vos *Dossiers racines* (`Root Folders`), vos *Profils de qualité* (`Quality Profiles`) et l'option de lancement immédiat de la recherche lors de l'ajout.

### Les huit capteurs

| Capteur | Film |
| :--- | :--- |
| `sensor.cinema_nostalgia_daily_movie` | Film du jour |
| `sensor.cinema_nostalgia_movie_1` | Mercredi |
| `sensor.cinema_nostalgia_movie_2` | Jeudi |
| `sensor.cinema_nostalgia_movie_3` | Vendredi |
| `sensor.cinema_nostalgia_movie_4` | Samedi |
| `sensor.cinema_nostalgia_movie_5` | Dimanche |
| `sensor.cinema_nostalgia_movie_6` | Lundi |
| `sensor.cinema_nostalgia_movie_7` | Mardi |

Chaque capteur expose notamment `tmdb_id`, `imdb_url`, `poster_url`, `date`, `day_name`, `is_today` et `in_radarr`. L'affiche est aussi disponible via l'image du capteur. Le planning change à 00 h 00 min 05 s le mercredi, selon le fuseau horaire de Home Assistant.

Lors d'une mise à jour, les identifiants français créés par défaut pour les capteurs sont renommés et les anciennes entités d’affiche et de bouton sont retirées du registre. Vérifiez les références à ces entités dans vos cartes et automatisations. Les identifiants de capteur personnalisés sont conservés.

### Actions Home Assistant

Demandez le film de votre choix dans **Outils de développement → Actions**, avec son identifiant TMDB.

```yaml
action: cinema_nostalgia.add_to_radarr
data:
  tmdb_id: 603
```

Dans une automatisation, remplacez la valeur de `tmdb_id` par un modèle tel que `"{{ state_attr('sensor.cinema_nostalgia_daily_movie', 'tmdb_id') }}"`. Pour demander un film de la semaine, utilisez le capteur du créneau correspondant. Si le film est déjà dans Radarr, l’action réussit sans créer de doublon. Le lancement de la recherche dépend du réglage Radarr de Cinema Nostalgia.

| Action | Effet |
| :--- | :--- |
| `cinema_nostalgia.mark_seen` | Marque le film du jour comme vu et tire un remplaçant si possible. |
| `cinema_nostalgia.repick_today` | Tire un autre film pour aujourd’hui. |
| `cinema_nostalgia.reset_seen` | Vide l’historique des films vus et la liste des films sautés cette semaine. |

### Exemple de carte Lovelace

```yaml
type: vertical-stack
cards:
  - type: picture-entity
    entity: sensor.cinema_nostalgia_daily_movie
    show_name: false
    show_state: true
    aspect_ratio: '2:3'
  - type: entities
    entities:
      - sensor.cinema_nostalgia_movie_1
      - sensor.cinema_nostalgia_movie_2
      - sensor.cinema_nostalgia_movie_3
      - sensor.cinema_nostalgia_movie_4
      - sensor.cinema_nostalgia_movie_5
      - sensor.cinema_nostalgia_movie_6
      - sensor.cinema_nostalgia_movie_7
```

## 🙏 Attribution & Source des données

<p align="left">
  <a href="https://www.themoviedb.org/">
    <img src="https://www.themoviedb.org/assets/2/v4/logos/v2/blue_long_2-9665a76b1ae401a510ec1e0ca40ddcb3b0cfe45f1d51b77a308fea0845885648.svg" alt="TMDB Logo" width="260">
  </a>
</p>

> **This product uses the TMDB API but is not endorsed or certified by TMDB.**  
> *Ce produit utilise l'API TMDB mais n'est ni approuvé ni certifié par TMDB. Les métadonnées cinématographiques et les affiches proviennent de [The Movie Database (TMDB)](https://www.themoviedb.org/).*

---

Développé par **[UMAC Company](https://umac-company.com/en/softwares/ha-cinema-nostalgia)**. Licence MIT.
