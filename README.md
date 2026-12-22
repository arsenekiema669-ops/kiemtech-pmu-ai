# KIEMTECH PMU IA

Analyse des courses PMU du jour : arrivée probable, cotes, chances de chaque
cheval (victoire, top 3, top 5) et les 3 combinaisons les plus probables
(couplé gagnant, couplé placé, trio).

**Adresse :** https://arsenekiema669-ops.github.io/kiemtech-pmu-ai/

Sur téléphone : ouvrir l'adresse dans Chrome puis « Installer l'application ».

## Fonctions

- **Accueil** : présentation, inscription et connexion par e-mail (Supabase Auth).
- **Courses** : toutes les courses du jour et leurs pronostics (accessible sans compte).
- **Pronostic IA** : la sélection du modèle pour le Quinté+.
- **Historique** : les pronostics suivis par l'utilisateur, avec leur résultat.
- **Statistiques** : pronostics suivis, gagnants, perdus, taux de réussite.

Comptes, historique et statistiques sont stockés dans Supabase
(`user_metadata.kiemtech.picks`), la clé utilisée dans `config.js` est la clé
publique du projet.

## Connexion Google

1. Google Cloud Console → API et services → Identifiants → « Créer des identifiants »
   → ID client OAuth (application Web). URI de redirection autorisé :
   `https://rxbqwxulliondaqygnml.supabase.co/auth/v1/callback`
2. Supabase → Authentication → Sign In / Providers → Google : coller l'ID client
   et le secret, activer.
3. Supabase → Authentication → URL Configuration : Site URL
   `https://arsenekiema669-ops.github.io/kiemtech-pmu-ai/` et ajouter la même
   adresse dans « Redirect URLs ».

Le bouton « Continuer avec Google » apparaît automatiquement dans l'application
dès que le fournisseur est actif.

## Données

- `kiemtech_pmu_ia.py` interroge l'API publique PMU (partants, conditions) et
  récupère les cotes Simple Gagnant du marché (ZEturf).
- Probabilité de victoire = 1 ÷ cote, normalisée pour retirer la marge.
- Top 3, top 5, couplés et trio : modèle de Harville simulé (25 000 tirages).
- `.github/workflows/quotidien.yml` régénère `races.json` chaque jour à 05:30 UTC.

## Utilisation locale

```bash
python3 kiemtech_pmu_ia.py                  # Quinté+ du jour, en texte
python3 kiemtech_pmu_ia.py --data races.json # données de l'application
python3 kiemtech_pmu_ia.py --app page.html   # page autonome (hors application)
python3 kiemtech_pmu_ia.py --date 2026-12-23 --course R3C1
```

Aucune dépendance : Python 3.8+ et internet. Pour l'application, servir le
dossier en HTTP (les comptes utilisent Supabase, indisponible en `file://`) :
`python3 -m http.server 8000`.

## Prototype d'origine

L'ancien démonstrateur (données fictives) reste accessible dans `demo/`.

## Avertissement

Estimations issues du marché, pas des certitudes : les courses restent un jeu de
hasard. Réservé aux adultes.
