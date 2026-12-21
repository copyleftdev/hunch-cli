# Hunch CLI · alpha 10 (0.1.0a10)

Build and replay [Hunch Draft 0.2](https://github.com/copyleftdev/hunch/tree/main/0.2) playbooks. Python 3.11+; install from this directory with `uv tool install .`. Direct public repository access needs the GitHub CLI (`gh auth login`). No Hunch registry account, model credentials or specification checkout required.

## Trace a decision

Run these offline from `0.2/examples` in the source checkout. Choose a new file in an existing private directory:

```sh
hunch receipt route.json record.json evidence.json ~/private/receipt.json
hunch receipt route.json record.json evidence.json ~/private/receipt.json --verify
```

The billing example reads `queue.confidence` (0.90), not the selected probability (0.95). It returns `review` at rule 1 because 0.90 is below 0.925. The receipt includes each comparison up to the first match, the fallback flag, recipe revision, declared model and SHA-256 of each input file. Keep the originals: verification replays and compares exact receipt bytes. Even whitespace changes to an input invalidate the receipt. This does not authenticate the author or prove a model ran. Treat the trace and hashes as sensitive even though the receipt omits raw ticket text.

## Evaluate a private holdout

Freeze the recipe first. Have an independent evaluator keep the cases and one persistent, private ledger directory outside the repository. Create that directory once. Use the same ledger across revisions.

```sh
hunch holdout route.json ~/private/cases.json --development ~/private/dev.json --ledger ~/private/ledger --check
hunch holdout route.json ~/private/cases.json --development ~/private/dev.json --ledger ~/private/ledger
```

`dev.json` is a nonempty array of all development evidence objects, e.g. `[{"ticket":"Example from development"}]`. Each private case has exactly two fields: `record` (a complete recorded Hunch object including request evidence) and `expected` (an independently assigned decision label, not a rule index). Put 1–10,000 cases in a JSON array. Both commands support text inputs only. Limit recipe, standalone record and evidence files to 1 MiB each, evaluation files to 16 MiB each.

Alpha 10 adds `--check` for the evaluator. It checks eligibility without comparing policy rules, scoring, reserving or retiring cases. Exit 0 means the data was valid at check time. Keep diagnostics private: they distinguish empty sets, invalid labels, duplicates, development overlap, incomplete records and retired evidence. The scoring command rechecks the inputs.

The evaluator compares parsed evidence objects, not filenames, scores or expected labels. Scoring returns the recipe digest, status, total, mismatch count and a random `run_id`. Both passing and failing runs save `run-<run_id>.json` inside the private ledger with the report, CLI version and SHA-256 of the exact case and development files. Keep these originals for comparison. The receipt is not signed. Never publish private hashes or give policy authors ledger access.

Scoring exits 0 when all labels match, 1 on mismatches and 2 on invalid input or a blocked run. Each case is retired before results are returned. An interruption or receipt write failure can leave retired cases without a report. Keep the markers and use fresh cases. Use a trusted local directory supporting hard links.

This guard depends on the evaluator controlling the data and ledger. It cannot detect paraphrases, omitted development examples or a reset ledger. Small groups can reveal individual results. Use meaningful batches and do not publish the ledger. Agreement on a holdout does not establish production accuracy.

## Test malformed answers (alpha 10)

Run `hunch test . --malformed` in a local author package. The CLI creates a valid synthetic record, then changes one answer at a time and runs the replay reader. Missing fields, nulls, wrong numeric types, out-of-range values, unknown choices and broken distributions must be rejected before any rule comparison. A valid answer that triggers `review` is still a decision, not a rejection.

Removing a whole answer is different: replay must be `incomplete` if the policy requires that question. An unused question may be absent, but its answer must still be valid if supplied. The report separates controls from invalid probes using `expected` and `actual`. Exit 0 means all checks matched, 1 means a mismatch, 2 means invalid or unsupported input.

Supports text-only packages with up to 32 questions (Choice, Score and Noul). No sidecar, model calls or private records needed. Run `--boundaries` separately to check the intended decisions for valid inputs.

## Test confidence boundaries

Run `hunch test . --boundaries` in a local author package. This checks synthetic policy inputs only, without reading evidence, contacting a registry or calling a model. It supports policies over choice and confidence bound to the same Choice question.

An optional `hunch.tests.json` freezes your expectations. For Support Route 1.1.0:

```json
{
  "version": "1",
  "boundaries": [
    {"choice":"billing", "cutoff":0.90, "expected":[["review",1],["pass",2],["pass",2]]}
  ],
  "cases": [
    {"choice":"__review__", "confidence":0.99, "expected":["review",0]},
    {"choice":"__review__", "confidence":0.10, "expected":["review",0]}
  ]
}
```

Each triple tests the nearest binary64 value below the declared cutoff, equality, then the nearest above. Use an interior cutoff (0 < cutoff < 1); use individual cases for endpoint checks. Each expectation includes the decision and zero-based rule index (rule count for fallback). A rule reorder can change the index without changing the label. Keep the test values fixed when changing policy. Add a group for each boundary you want protected. Passing checks only verifies the listed inputs, not model quality or exhaustive coverage.

Exit 0 means all expectations matched. Exit 1 means a mismatch or `unverified`: without the file, the CLI shows observations for all choices at current confidence boundaries within [0,1] but cannot infer your intent. Exit 2 means invalid input or unsupported policy. The local file is not compiled or installed. Use a regular file up to 64 KiB with at least one group, at most 128 groups and controls combined, and up to 64 choices of 128 characters each.

## Check discovery before publishing

Run this from a playbook directory after [installing alpha 10](#install-the-release):

```sh
hunch doctor . --repo owner/repo --query "billing tickets" --query "ticket routing" --strict
```

Doctor compiles locally and checks optional `hunch.discovery.json`. It never writes, contacts the registry, or reads examples. Use `hunch try .` separately to verify bundled examples. Supply `--repo` to include the intended package address; otherwise only the recipe identity and discovery fields contribute. This predicts CLI matches for one listing, not indexing or browser ranking.

The JSON report lists redundant keywords and explains each query. `missing_terms` lists absent words; `identity_only` means the query looks like a coordinate, so keywords cannot fix it. `no_search_terms` means no searchable terms remain. Replace redundant keywords with accurate alternatives; keep at least one keyword. Without `--query`, doctor just checks the listing. Misses are advisory unless `--strict` is set (exit 1 after printing the report). Invalid input exits 2.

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

## Check freshness

```sh
hunch search "caption completeness" --public --status
hunch search --refresh copyleftdev/hunch-caption-gap --status
hunch search "caption completeness" --catalog catalog.json --status
```

Discovery lists the highest matching package version first within each repository. An exact older address still works. Without `--status` the result remains a JSON array. With it, `releases` contains the matches alongside `source`, `updated` and `age_seconds`. Age uses the UTC snapshot timestamp, not the download time or file modification time. Missing, invalid or future timestamps give null time and age.

`--refresh owner/repo` checks just that lowercase repository via authenticated `gh`, ignoring `HUNCH_REGISTRY`. It checks the current public `hunch-playbook` topic and version tags, compiling fixed data files without running author code. This can take multiple API reads per tag. A full page of 100 tags, a failed read or an invalid versioned release stops the check rather than returning partial results. It never falls back to Pages, saves a snapshot, or changes installed dependencies. The timestamp is when this direct check finished. It has no registry pin history: verify against trusted pins before installing.

## Install the release

With [uv](https://docs.astral.sh/uv/), install the wheel directly from [GitHub Releases](https://github.com/copyleftdev/hunch-cli/releases/tag/v0.1.0-alpha.10). The release also includes SHA256SUMS.

```sh
uv tool install https://github.com/copyleftdev/hunch-cli/releases/download/v0.1.0-alpha.10/hunch_playbooks-0.1.0a10-py3-none-any.whl
hunch --help
```

To author a playbook, [create a repository from the template](https://github.com/copyleftdev/hunch-template/generate) and follow its README. To find other authors' playbooks, [run the discovery indexer](https://github.com/copyleftdev/hunch-registry#readme). If you already know the repository and version, skip discovery.

## Compare two releases

From a fresh directory, download the synthetic example files and install both versions of [Support Route](https://github.com/copyleftdev/hunch-support-route):

```sh
git clone --depth 1 --branch v0.1.0-alpha.10 https://github.com/copyleftdev/hunch-cli.git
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
