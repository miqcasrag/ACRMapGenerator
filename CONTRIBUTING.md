# Contributing

Contributions are welcome: new stages, fixes to existing ones, new data providers for other countries,
and improvements to the pipeline.

Read [docs/architecture.md](docs/architecture.md) first. It describes the structure that changes are expected to fit.

## What goes where

| Contribution | Where | Licence |
|---|---|---|
| A new stage, or corrections to one (its line, road surfaces, reference notes) | `examples/<location>/` ([examples/README.md](examples/README.md#adding-one)) | CC BY-SA 4.0 |
| Open data for another country or region | a provider in `src/acr_map_generator/sources/<kind>/` | MIT OR Apache-2.0 |
| A new processing or export step | `src/acr_map_generator/`, registered in `pipeline.STEPS` | MIT OR Apache-2.0 |
| The app's text in your language | `src/acr_map_generator/gui/web/locales/<lang>/` ([Translating the app](#translating-the-app)) | MIT OR Apache-2.0 |

By submitting a contribution you agree that it is licensed under the licence of the part you change
(inbound = outbound): code under MIT OR Apache-2.0, stage files under CC BY-SA 4.0.

## Rules

- **Open data only.** Every data source must allow commercial use of derived content. State its licence and the
  required attribution in the provider's `SourceInfo`. No scraping of services whose terms forbid it
  (Street View, Google 3D Tiles, ...).
- **Shipped geometry comes from LiDAR/DEM, not OSM.** OSM may locate the route and suggest attributes. It must not
  end up in exported geometry.
- **No game files, no generated data.** This tool never reads or writes game data. Don't commit game assets, `.pak` /
  `.ucas` / `.utoc` / `.uasset` files, `.usmap` mappings, Oodle libraries, screenshots showing game art, logs with
  personal paths, or anything from `data/` (downloaded geodata, meshes) or `out/` (Stage IRs). `scripts/check_repo_content.py`
  enforces this for tracked files.
- **Stops at Stage IR.** Building, packaging and installing game mods is acr-extrastages' job. Don't add tooling here
  that builds, bundles or uploads game paks.
- **Offline, single-player.** Stages are meant for offline, single-player play, the same policy as acr-extrastages.
  Don't add features aimed at multiplayer, leaderboards or competitive modes, or at hiding stages from the game or
  from anti-cheat.
- **Structure first.** New data goes in as a provider of a data kind. New processing goes in as a pipeline step with
  its parameters, dependencies and code files, so fingerprints stay correct (`tests/test_pipeline_code.py`
  checks the code files).
- **Stage names:** `display_name` uses place names only, never event trademarks.

## Translating the app

The app's text (menus, buttons, tooltips, messages) is in `src/acr_map_generator/gui/web/locales/`, a folder per
language with a file for each part of the app: `app.json` (the top bar, Settings, About), `map.json` (the project
tree and the map), then one per step (`route.json`, `terrain.json`, ... `install.json`). `en/` is the reference, the
others follow its keys ([i18next](https://www.i18next.com)'s JSON v4, flat keys). A key not translated, a file not
there, or a value `""` reads in English, so a language can be translated a part at a time. Settings, Language picks
one, at once.

- **A new language**: copy `en/` to `<code>/` (ISO 639-1: `fr`, `es`, `pl`, ...), translate the values (all the
  parts, or `app.json` and some of the others), add the code and the language's own name to `LANGUAGES` in
  `gui/web/i18n.js` and its plural forms to `PLURALS` in `tests/test_i18n.py`. One language per pull request,
  ideally with someone else who reads it to review.
- **Terms**: `terms.json` in each language's folder lists the app's things (stage, line, call, rally items, ...):
  in `en/` what each means (`terms.<thing>.note`), in yours the word you use for it, so the whole app calls a thing
  the same way. Start a new language there. The app does not read it.
- **Keep** what is between `{{` and `}}` as it is (the app puts a number or a name there), and `<b>` / `<code>` where the
  English has them.
- **Plurals**: a key with `_one` / `_other` in English takes your language's forms (`_one`, `_few`, `_many`, `_other`
  for Polish or Russian; `_other` alone for Korean or Japanese).
- **Not translated**: the co-driver's calls and pacenote words (the game's co-driver speaks English, and they are rally
  terms), the stage file's keys, the logs and the command line, the names of data sources (IGN, LiDAR HD, OSM), and
  the licence and terms of use (English is the reference).

`tests/test_i18n.py` checks every file: its keys, placeholders and plural forms, and that the English the page holds
is the one in `en/`.

## AI-assisted contributions

This project itself is developed with AI coding assistants, and contributions made with them are welcome, on the
same terms as any other:

- **You are responsible for what you submit.** Read and understand every change, run the tests, and check the result
  (e.g. build the stage and look at it). Unreviewed generated code or stage data will be declined.
- **Say so in the pull request** when a substantial part was generated (a new module, a large refactor, a new stage
  file). A single line is enough. No commit trailers are needed.
- **Licensing is on you.** Don't submit code or data an assistant reproduced from sources whose licence doesn't allow
  it. Everything must fit the repository's licences (MIT OR Apache-2.0 for code, CC BY-SA 4.0 for stage files).

## Development

```
uv sync
uv run pytest                                # tests run offline on synthetic data
uv run ruff check . && uv run ruff format .
uv run python scripts/check_repo_content.py  # no game data, generated data or big files
```

CI runs the same checks on every push and pull request. User-visible changes go into `CHANGELOG.md`
under `[Unreleased]`.

Start each pull request from `main`, one feature per pull request, so it can be reviewed and merged on its own. If
it can only work on top of another open pull request, say so at the top and keep it to its own commits; once that
one is merged, rebase on `main`. Changes to `builder/` go in commits of their own (docs/architecture.md, Changing
the builder).

For a stage contribution, run `uv run acr-map-generator validate <id>` and `build <id>`. In the pull request,
say how you checked the result, e.g. with the Blender viewer or in game.

Larger changes (new formats, schema changes, new data kinds) should start as an issue, so the design can be agreed
before the code is written.
