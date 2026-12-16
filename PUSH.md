# Push guide

The repository already has its history, with commits authored as Kad-19.

1. Create an **empty** repository on GitHub, for example `halden-harness`. Don't add a README or a license.
2. In this folder, run:
```
git remote add origin https://github.com/Kad-19/halden-harness.git
git branch -M main
git push -u origin main
```
3. Optional: add `HARNESS_REPO_URL=https://github.com/Kad-19/halden-harness` to `.env`, so release
   records link to it.

`.env` and `data/` are git-ignored, so your keys and run data are never pushed.
