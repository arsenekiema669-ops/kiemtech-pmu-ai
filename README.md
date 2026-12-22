# KIEMTECH PMU IA

Application web des courses PMU : chaque matin, une page publique est régénérée
automatiquement avec l'arrivée probable de toutes les courses du jour, les cotes,
les chances de chaque cheval (victoire, top 3, top 5) et les 3 combinaisons les
plus probables (couplé gagnant, couplé placé, trio).

**Adresse :** https://arsenekiema669-ops.github.io/kiemtech-pmu-ai/

Sur téléphone : ouvrir l'adresse dans Chrome, puis « Installer l'application »
(ou menu ⋮ → « Ajouter à l'écran d'accueil »).

## Comment ça marche

- `kiemtech_pmu_ia.py` interroge l'API publique PMU (partants, conditions) et
  récupère les cotes Simple Gagnant du marché (ZEturf).
- Probabilité de victoire = 1 ÷ cote, normalisée pour retirer la marge du preneur.
- Top 3, top 5, couplés et trio : modèle de Harville, simulé sur 25 000 tirages.
- `.github/workflows/quotidien.yml` régénère `index.html` chaque jour à 05:30 UTC
  et le publie (GitHub Pages).

## Utilisation locale (Termux ou ordinateur)

```bash
python3 kiemtech_pmu_ia.py                  # Quinté+ du jour, en texte
python3 kiemtech_pmu_ia.py --app page.html  # application complète du jour
python3 kiemtech_pmu_ia.py --date 2026-12-23 --course R3C1
```

Aucune dépendance : Python 3.8+ et internet.

## Prototype d'origine

L'ancien démonstrateur (données fictives, scores pédagogiques) reste accessible
dans `demo/`.

## Avertissement

Les probabilités sont des estimations issues du marché, pas des certitudes : les
courses restent un jeu de hasard. Réservé aux adultes.
