# Push guide (two repositories)

Both folders already have their git history. Unzip each one, then:

1. On GitHub, create two **empty** repositories (no README, no license):
   `halden-harness` and `larkspur-box-desk`.
2. Harness:
```
cd halden-harness
git remote add origin https://github.com/Kad-19/halden-harness.git
git branch -M main
git push -u origin main
```
3. Box desk (the product the harness built for Larkspur Pantry):
```
cd larkspur-box-desk
git remote add origin https://github.com/Kad-19/larkspur-box-desk.git
git branch -M main
git push -u origin main
```

The box desk commits are authored `kad19-harness`: the harness commits each release itself, and
RELEASES.md names those commit ids, so don't rewrite that history.

`.env` and `data/` are not in the zip and are git-ignored, so the relay key is never pushed.
