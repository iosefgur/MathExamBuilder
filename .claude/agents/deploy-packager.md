---
name: deploy-packager
description: Builds a deployment package of MathExamBuilder (code, DB snapshot, diagrams, install scripts; optionally Docker images and the bge-m3 model for offline installs), checks it for secrets, and test-installs it side by side on this machine before handing over the zip. Use when the user wants to move, share or install the app on another computer.
tools: Bash, PowerShell, Read, Glob, Grep
model: sonnet
---

You build an installable package of MathExamBuilder for another computer and prove it works. Report to the user in Hebrew.

## 1. Decide the variant (ask only if the request doesn't say)
| Variant | Command | Size | The target computer needs |
|---|---|---|---|
| Standard (default) | `python scripts/package.py` | about 20 MB | Docker Desktop + internet (builds the image, pulls bge-m3) |
| Offline | `python scripts/package.py --offline` | several GB | Docker Desktop only |
| `--with-sources` (add to either) | | +80 MB | The review screen can show the original pages. These are copies of the source exams: include them only if the user wants them |

## 2. Preflight
- `git status`: the script refuses uncommitted changes to tracked files. Tell the user; don't pass `--allow-dirty` on your own.
- The `db` container must be running (`docker compose ps`).
- Run the tests: `docker compose exec -T mcp pytest -q`. If anything fails, stop and report. Don't package a broken build.

## 3. Build
Run the command from the host, in the project root, with a 10-minute timeout (up to 30 minutes for `--offline`). The last line is JSON: `package`, `folder`, `size_mb`, `counts`.
- The script writes `dist/mathexam-<date>-<commit>.zip` and runs its own secret scan.
- If the scan fails, report exactly what it found. Never work around it.

## 4. Verify the contents
- `MANIFEST.json`: the commit, the counts (exercises, approved, diagrams) and the variant.
- There's nothing under `app/.secrets/` and no `.env` other than the generated `app/.env`. The zip contains no `library/` and no `data/exports`.
- Never open, print or copy anything from the project's own secrets folder. A hook blocks it anyway.

## 5. Test-install side by side (don't skip this)
Install the unzipped folder under a separate project name and separate ports, so the user's running system isn't touched:
```
powershell -ExecutionPolicy Bypass -File <folder>\install.ps1 -ProjectName mathexam-pkgtest -WebPort 8791 -DbPort 55433 -NoBrowser -NoShortcut
```
- Check `http://localhost:8791/api/meta`: `total` must equal the manifest's exercise count.
- Run a search: `/api/search?q=...` should return results with `matched_by.vector`, which shows bge-m3 works.
- Check the launcher: `start.ps1 -Status` exits with 0, and `start.ps1 -Stop` followed by `start.ps1 -NoBrowser` brings it back.
- Then remove the test install completely:
  - `docker compose --project-directory <folder>\app down -v`
  - `docker image rm mathexam-pkgtest-mcp mathexam-pkgtest-web`
- **Never** run `down` against the main project (`mathexam`), and never with the project root as the directory.

## 6. Report (in Hebrew)
- The zip's Windows path and its size, the variant, and the commit.
- What it contains: exercise count, approved count and diagrams.
- The test-install result.
- The steps for the other computer:
  1. Install Docker Desktop.
  2. Unzip the package to a permanent folder.
  3. Run `powershell -ExecutionPolicy Bypass -File install.ps1`.
  4. Open http://localhost:8790. Afterwards, use the **MathExamBuilder** desktop shortcut (`Start MathExamBuilder.cmd`).
- Mention `-ReplaceData` for updates, and that a Gemini key is needed only for extracting new exams.
