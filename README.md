# Hunch CLI · alpha 5 (0.1.0a5)

Build and replay [Hunch Draft 0.2](https://github.com/copyleftdev/hunch/tree/main/0.2) playbooks. Python 3.11+; install from this directory with `uv tool install .`. Direct public repository access needs the GitHub CLI (`gh auth login`). No Hunch registry account, model credentials or specification checkout required.

## Search and try

[Install the release](#install-the-release), then try a playbook without cloning it:

```sh
hunch search "README vs CLI help"
hunch try copyleftdev/hunch-doc-drift@1.1.0
# From a local playbook checkout instead:
hunch try .
```

Search reads the [public catalog](https://copyleftdev.github.io/hunch-registry/catalog.json) or a saved copy. JSON results include the release address, commit, artifact SHA-256 and any discovery metadata. Search by address or recipe substring, or combine whole words from descriptions, categories, keywords and identities. A catalog listing is not an endorsement.

Choose a release with examples. Replace the sample address and set the optional pins from a trusted source. `try` verifies the root `hunch.examples.json` against the release digest at the same commit, or uses the current playbook directory with `try .`. It replays 1–8 recorded cases without installing, running repository code, calling a model or loading assets. Success prints only names and decisions, e.g. `[{"name":"ticket-1","decision":["review",1]}]`. Invalid, incomplete or mismatched examples fail the entire command.

Use `hunch search support --catalog catalog.json` for a saved catalog. To pin a remote demo use `hunch try owner/repo@1.2.3 --commit "$COMMIT" --sha256 "$ARTIFACT"`.

`hunch search support --public --save-catalog catalog.json` ignores `HUNCH_REGISTRY` for this search and saves the entire public catalog to a new file. Use `--catalog catalog.json` to search that snapshot offline. Snapshots can become stale. Hunch never switches sources on failure, overwrites a snapshot, or saves the example files with the catalog.

## Install the release

With [uv](https://docs.astral.sh/uv/), install the wheel directly from [GitHub Releases](https://github.com/copyleftdev/hunch-cli/releases/tag/v0.1.0-alpha.5). The release also includes SHA256SUMS.

```sh
uv tool install https://github.com/copyleftdev/hunch-cli/releases/download/v0.1.0-alpha.5/hunch_playbooks-0.1.0a5-py3-none-any.whl
hunch --help
```

To author a playbook, [create a repository from the template](https://github.com/copyleftdev/hunch-template/generate) and follow its README. To find other authors' playbooks, [run the discovery indexer](https://github.com/copyleftdev/hunch-registry#readme). If you already know the repository and version, skip discovery.

## Compare two releases

From a fresh directory, download the synthetic example files and install both versions of [Support Route](https://github.com/copyleftdev/hunch-support-route):

```sh
git clone --depth 1 --branch v0.1.0-alpha.5 https://github.com/copyleftdev/hunch-cli.git
cd hunch-cli
hunch install copyleftdev/hunch-support-route@1.0.0 first.json --sha256 bcf4246b64c38c1d87a99bc5f7b38e7226ce60a7d348b0523a205ae399801712
hunch install copyleftdev/hunch-support-route@1.1.0 second.json --sha256 52c722bbb1570f1cc159824494fc6c81905c9f36516ef7fe139060b024564243
hunch compare first.json second.json 0.2/examples/record.json 0.2/examples/evidence.json
```

Expect review at rule 1, then pass at fallback 2. Replay and comparison work offline. These labels grant no permission to act. Incomplete comparisons return null for `changed`.

`install` bypasses `HUNCH_REGISTRY`. It reads only four data files from an exact public GitHub tag, validates them and writes one compiled JSON recipe. Use lowercase `owner/repo@1.2.3`. Keep the JSON receipt on stdout: it includes repository ID, tag target, commit, source hashes and artifact SHA-256. Supply trusted `--commit` and `--sha256` values on subsequent installs. Tags can move; first use does not authenticate authors. No automatic updates.

`hunch build DIRECTORY output.json` compiles the same files locally: `hunch.toml`, `recipe.json`, `questions.json`, `policy.json`. `hunch init` instead writes a single compiled starter. `validate` and `inspect` read compiled recipes. No repository scripts run.

`publish`, `export` and `pull` use the separate flat recipe catalog. For legacy search, pass `--registry` before `search` or set `HUNCH_REGISTRY`; `--catalog` selects discovery instead. Publish is local only. Never publish private evidence or records. Remote catalogs are read-only HTTPS snapshots.

## Project dependencies

In a new directory, try these commands or copy pinned commands from the [registry](https://copyleftdev.github.io/hunch-registry/):

```sh
hunch init --project
hunch add copyleftdev/hunch-claim-check@1.0.0
hunch add copyleftdev/hunch-catalog-match@1.0.0
hunch list
hunch install --offline
hunch remove copyleftdev/hunch-claim-check
```

Commit `hunch.project.json` and `hunch.lock` together. Ignore `.hunch/` and `.hunch-writing/`. Run commands in the project root. The author package's `hunch.toml` and the original `hunch init [OUTPUT]` starter are separate.

On a fresh checkout, `hunch install` fetches each release directly from GitHub and checks the complete receipt against the lock, including owner and repository IDs, exact tag target, commit, four source hashes, recipe reference and artifact digest. It never updates the lock. `--offline` verifies cached recipe bytes and references only; it cannot detect remote changes. `list` reports locked metadata and paths, not cache health. Example: `.hunch/packages/copyleftdev/hunch-claim-check/1.0.0/recipe.json`.

One exact version per repository. `add` accepts trusted `--commit` and `--sha256` pins. Without them the first resolution is trust on first use. `remove` forgets the pin, leaving cached bytes alone. Re-adding is a new trust decision. No automatic upgrades or transitive dependencies. Use a trusted local directory. A failed install may leave verified cache entries; it never overwrites differing bytes. If interrupted, check that no writer is running, restore both metadata files together from version control and remove the empty `.hunch-writing` directory before retrying.

Run `python -B -m unittest discover -s tests` or `uv build`. The bundled reader and synthetic examples derive from the Apache-2.0 Hunch project; the reader exposes recipe validation for the CLI.
