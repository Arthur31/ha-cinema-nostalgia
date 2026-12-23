# 🎬 Cinema Nostalgia — Home Assistant Integration

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/Arthur31/ha-cinema-nostalgia)](https://github.com/Arthur31/ha-cinema-nostalgia/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Cinema Nostalgia** est une intégration Home Assistant (distribuée via HACS) qui vous propose chaque jour un film marquant sorti **au cinéma en France exactement la même semaine de l'année**, entre **1990 et l'année écoulée**.

Aucune clé API tierce ni serveur externe ne sont requis côté utilisateur : l'intégration s'appuie sur une base SQLite légère pré-compilée et publiée automatiquement dans les *GitHub Releases* du projet.

---

## ✨ Fonctionnalités

* **Ancrage sur le mercredi cinéma français :** Chaque mercredi, l'intégration identifie la semaine cinéma en cours et pioche **7 films** (un par jour du mercredi au mardi, issus de 7 années différentes) parmi les meilleures sorties salles historiques de cette semaine précise.
* **Algorithme de classement hybride (Pop-Culture & Cinéma FR) :** Combine le volume de votes, les recettes box-office, la note moyenne et une pondération francophone afin d'équilibrer blockbusters internationaux, grands films d'animation et classiques français, tout en écartant les ressorties et les courts-métrages.
* **Zéro configuration API :** Téléchargement et mise à jour automatiques de la base SQLite compressée (~1,5 Mo) depuis GitHub Releases.
* **Gestion manuelle des films « Déjà vus » :** Un film proposé n'est jamais écarté définitivement sans votre action. Utilisez le bouton **Marquer comme vu** pour l'exclure des prochains tirages, **Repiocher** pour simplement changer d'idée aujourd'hui, ou **Réinitialiser les films vus** pour repartir de zéro.
* **Passerelle Radarr optionnelle :** Vérifie si le film du jour est déjà présent dans votre médiathèque locale (`in_radarr`) et permet de l'envoyer en téléchargement vers Radarr en un clic.

---

## 🔄 Mise à jour des données & Conformité TMDB (Règle des 6 mois)

Afin d'éviter des milliers de requêtes redondantes depuis chaque instance domotique tout en respectant les conditions d'utilisation de l'API TMDB (qui limitent la mise en cache des métadonnées à **6 mois maximum**) :

1. **GitHub Actions semestrielle (`build_db.yml`) :** Un pipeline automatisé s'exécute deux fois par an (**1er janvier** et **1er juillet** à `04:00 UTC`, ou manuellement via `workflow_dispatch`). Il rafraîchit les métadonnées (notes, votes, nouvelles sorties de l'année écoulée) auprès de TMDB.
2. **Publication via GitHub Releases :** Le pipeline compile et compresse la base SQLite (`movies.db.gz`, ~1,5 Mo) et publie une nouvelle *GitHub Release* taguée `db-YYYY.MM.DD`.
3. **Synchronisation automatique dans Home Assistant :** Votre instance Home Assistant vérifie hebdomadairement si une nouvelle Release est disponible sur GitHub et met à jour sa base locale de manière transparente.

---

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

### Entités créées

| Entité | Type | Description |
| :--- | :--- | :--- |
| `sensor.cinema_nostalgia_film_du_jour` | Sensor | Titre & année du film, avec attributs complets (`imdb_id`, `tmdb_id`, `imdb_url`, `fr_release_date`, `rating`, `runtime`, `genres`, `overview`, `poster_url`, `in_radarr`, `seen_count`, `week_schedule`). |
| `image.cinema_nostalgia_affiche_du_jour` | Image | Affiche haute définition du film du jour. |
| `button.cinema_nostalgia_marquer_comme_vu` | Button | Ajoute le film à votre liste des « vus » et pioche un nouveau film pour aujourd'hui. |
| `button.cinema_nostalgia_repiocher_le_film_du_jour` | Button | Tire un autre film pour aujourd'hui sans exclure définitivement le film actuel. |
| `button.cinema_nostalgia_ajouter_a_radarr` | Button | *(Si Radarr actif)* Envoie le film du jour à Radarr. |
| `button.cinema_nostalgia_reinitialiser_les_films_vus` | Button | *(Catégorie Configuration)* Vide l'historique des films marqués comme vus. |

---

## 🖥️ Exemple de carte Dashboard (Lovelace)

Ajoutez une carte manuelle en YAML sur votre tableau de bord Home Assistant :

```yaml
type: vertical-stack
cards:
  - type: picture-entity
    entity: image.cinema_nostalgia_affiche_du_jour
    show_name: false
    show_state: false
    aspect_ratio: "2:3"
  - type: markdown
    content: >
      {% set s = 'sensor.cinema_nostalgia_film_du_jour' %}
      ## 🎬 {{ state_attr(s, 'title') }} ({{ state_attr(s, 'year') }})
      ⭐ **{{ state_attr(s, 'rating') }}/10** · ⏱️ {{ state_attr(s, 'runtime') }} min · 🗓️ Sortie salle FR : `{{ state_attr(s, 'fr_release_date') }}`
      🏷️ *{{ (state_attr(s, 'genres') or []) | join(', ') }}* · [Fiche IMDb ({{ state_attr(s, 'imdb_id') }})]({{ state_attr(s, 'imdb_url') }})

      {{ state_attr(s, 'overview') }}

      {% if state_attr(s, 'in_radarr') == true %}
      ✅ **Déjà présent dans votre bibliothèque Radarr**
      {% elif state_attr(s, 'in_radarr') == false %}
      📥 *Absent de Radarr*
      {% endif %}
      *(Films marqués comme vus : {{ state_attr(s, 'seen_count') | default(0) }})*
  - type: horizontal-stack
    cards:
      - type: button
        entity: button.cinema_nostalgia_marquer_comme_vu
        name: Déjà vu
        tap_action:
          action: toggle
      - type: button
        entity: button.cinema_nostalgia_repiocher_le_film_du_jour
        name: Autre film
        tap_action:
          action: toggle
      - type: button
        entity: button.cinema_nostalgia_ajouter_a_radarr
        name: Radarr
        tap_action:
          action: toggle
```

*(Note : pour le bouton « Réinitialiser les films vus », il reste accessible à tout moment dans Paramètres → Appareils et services → Cinema Nostalgia → Configuration, ce qui évite un clic accidentel depuis le dashboard).*

```yaml
type: custom:layout-card
layout_type: grid
cards:
  - type: markdown
    content: |
      {% set slots = [
        ('image.cinema_nostalgia_affiche_1', 'sensor.cinema_nostalgia_titre_1'),
        ('image.cinema_nostalgia_affiche_2', 'sensor.cinema_nostalgia_titre_2'),
        ('image.cinema_nostalgia_affiche_3', 'sensor.cinema_nostalgia_titre_3'),
        ('image.cinema_nostalgia_affiche_4', 'sensor.cinema_nostalgia_titre_4'),
        ('image.cinema_nostalgia_affiche_5', 'sensor.cinema_nostalgia_titre_5'),
        ('image.cinema_nostalgia_affiche_6', 'sensor.cinema_nostalgia_titre_6'),
        ('image.cinema_nostalgia_affiche_7', 'sensor.cinema_nostalgia_titre_7'),
      ] %}
      <div style="display:flex;gap:10px;overflow-x:auto;padding-bottom:6px;">
        {% for img, sen in slots %}
          {% set is_today = state_attr(sen, 'is_today') %}
          <div style="min-width:128px;flex:0 0 128px;border-radius:10px;padding:6px;border:{{ '2px solid #e53935' if is_today else '1px solid rgba(255,255,255,0.12)' }};background:{{ 'rgba(229,57,53,0.12)' if is_today else 'transparent' }};">
            <div style="display:flex;justify-content:space-between;align-items:center;font-size:12px;margin-bottom:4px;">
              <strong>{{ state_attr(sen, 'day_label') }} {{ state_attr(sen, 'date')[5:] }}</strong>
              {% if is_today %}<span style="background:#e53935;color:#fff;border-radius:999px;padding:1px 6px;font-size:10px;">TODAY</span>{% endif %}
            </div>
            <img src="{{ state_attr(sen, 'poster_url') }}" style="width:100%;aspect-ratio:2/3;object-fit:cover;border-radius:6px;display:block;" />
            <div style="margin-top:6px;font-size:12px;line-height:1.25;{{ 'font-weight:700;color:#ff8a80;' if is_today else '' }}">
              {{ states(sen) }}
            </div>
          </div>
        {% endfor %}
      </div>
```

---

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