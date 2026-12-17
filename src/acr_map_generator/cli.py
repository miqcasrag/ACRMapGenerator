"""Command line.

acr-map-generator new <id> [--location L]   create <location>/<stage>/<stage>.toml from the template
acr-map-generator import-route <id> <file> [--pick CODE | --points] [--reverse] [--surface S] [--gravel G] [--dry-run]
acr-map-generator import-route --all <file> [--location NAME] [--prefix ID]   every stage (folder) of a file
                                             route, timing and surfaces from a GPX / KML / KMZ / GeoJSON file
acr-map-generator validate <id>              check a stage file
acr-map-generator build <id> [--to STEP] [--only STEP] [--force]
acr-map-generator status <id> [--json]       per-step state
acr-map-generator list                       all stages
acr-map-generator stage-ir <id> [--fit-host | --from-m A --to-m B] [--id ID]   one-off IR export
acr-map-generator preview <id>               hillshade PNG with roads, route and centreline
acr-map-generator sources [kind]             data providers
"""

from __future__ import annotations

import argparse
import json

from . import pipeline
from .core import registry
from .core.stage import StageError, list_stages, load_stage, new_stage
from .core.surfaces import SURFACE_NAMES


def _print_event(e: dict) -> None:
    ev = e["event"]
    if ev == "skip":
        print(f"[{e['step']}] up to date")
    elif ev == "start":
        print(f"[{e['step']}] building ({e.get('reason') or 'requested'})")
    elif ev == "done":
        print(f"[{e['step']}] done in {e['seconds']} s")
    elif ev == "error":
        print(f"[{e['step']}] FAILED: {e['error']}")


def cmd_new(args: argparse.Namespace) -> None:
    try:
        p = new_stage(args.stage, args.location)
    except (StageError, FileExistsError) as e:
        print(e if isinstance(e, StageError) else f"{e} exists")
        raise SystemExit(1) from None
    print(f"created {p}")
    print(f"fill in the TODOs, then: validate {args.stage} / build {args.stage}")


def cmd_import_route(args: argparse.Namespace) -> None:
    from .core.trace import TraceError
    from .process.route_import import RouteImportError, import_all, import_route

    kw = dict(
        use_points=args.points,
        reverse=args.reverse,
        surface=args.surface,
        gravel=args.gravel,
        crs=args.crs,
        roads_file=args.roads,
        dry_run=args.dry_run,
    )
    try:
        if args.all:
            if len(args.args) != 1:
                raise StageError("with --all give only the file: import-route --all <file>")
            results = import_all(args.args[0], location=args.location, prefix=args.prefix, country=args.country, **kw)
        else:
            if len(args.args) != 2:
                raise StageError("give the stage id and the file: import-route <id> <file> (or --all <file>)")
            stage, file = args.args
            loc = {k: v for k, v in (("name", args.location), ("country", args.country)) if v}
            results = [import_route(stage, file, pick=args.pick, location=loc or None, **kw)]
    except (TraceError, RouteImportError, StageError) as e:
        print(f"import-route: {e}")
        raise SystemExit(1) from None
    if args.dry_run:
        for res in results:
            print(f"--- {res.stage_path.name} (not written) ---")
            print(res.text)


def cmd_validate(args: argparse.Namespace) -> None:
    try:
        st = load_stage(args.stage)
    except StageError as e:
        print(e)
        raise SystemExit(1) from None
    c, a = st.config, st.area
    print(
        f"{st.name}: OK - {c.stage.name} ({c.location.name}, {c.location.country}), {len(st.line)} line points, roads {c.route.roads or '-'}"
    )
    folder = st.path.parent.parent.name  # the project's
    if c.location.id != folder:
        print(f"  note: the location id {c.location.id!r} is not its project folder's name {folder!r}")
    print(f"  area {a.west:.4f},{a.south:.4f} .. {a.east:.4f},{a.north:.4f} ({a.crs}, {a.resolution} m)")
    for kind in registry.KINDS:
        try:
            print(f"  {kind}: {registry.select(kind, a).info.id}")
        except LookupError as e:
            print(f"  {kind}: NO PROVIDER ({e})")


def cmd_build(args: argparse.Namespace) -> None:
    res = pipeline.build(args.stage, targets=args.to, only=args.only, force=args.force, on_event=_print_event)
    if any(r["status"] == "failed" for r in res):
        raise SystemExit(1)


def cmd_status(args: argparse.Namespace) -> None:
    rows = pipeline.status(args.stage)
    if args.json:
        print(json.dumps(rows, indent=1))
        return
    for r in rows:
        when = f" (built {r['built_at']}, {r['seconds']} s)" if r.get("built_at") else ""
        why = f": {r['reason']}" if r.get("reason") else ""
        print(f"{r['step']:11} {r['state']:8}{why}{when}")


def cmd_list(args: argparse.Namespace) -> None:
    for sid in list_stages():
        try:
            st = load_stage(sid)
        except (StageError, FileNotFoundError) as e:
            print(f"{sid:40} INVALID ({str(e).splitlines()[0]})")
            continue
        rows = pipeline.status(st)
        ok = sum(r["state"] == "ok" for r in rows)
        total = sum(r["state"] != "n/a" for r in rows)
        print(
            f"{sid:40} {ok}/{total} steps ok  {st.config.stage.name} ({st.config.location.name}, {st.config.location.country})"
        )


def cmd_stage_ir(args: argparse.Namespace) -> None:
    from .export.stage_ir import export_all, export_stage_ir, longest_fitting_section

    stage = load_stage(args.stage)
    if args.from_m is None and args.to_m is None and not args.fit_host and not args.id:
        for p in export_all(stage):  # every configured variant
            print(f"wrote {p}")
        return
    a, b = args.from_m, args.to_m
    if args.fit_host:
        a, b = longest_fitting_section(stage)
        print(f"longest section fitting the host level: {a:.0f}-{b:.0f} m")
    print(f"wrote {export_stage_ir(stage, a, b, args.id)}")


def cmd_preview(args: argparse.Namespace) -> None:
    from .preview import render_preview

    st = load_stage(args.stage)
    print(f"wrote {render_preview(st.area, waypoints=[st.line[0], st.line[-1]])}")


def cmd_sources(args: argparse.Namespace) -> None:
    for p in registry.providers(args.kind):
        i = p.info
        print(f"{i.kind:8} {i.id:14} {i.title}")
        print(f"{'':23} coverage: {i.coverage} | licence: {i.licence}")


def cmd_codriver_voice(args: argparse.Namespace) -> None:
    from . import codriver

    game = codriver.find_game(args.game)
    if game is None:
        raise SystemExit("Assetto Corsa Rally not found: give its folder with --game (or set ACRMG_ACR_DIR)")
    print(f"game: {game}")
    if args.list:
        print(codriver.extract(game, list_only=True), end="")
        return
    print(f"extracting voices {args.voices} into {codriver.CODRIVER_DIR} (about a minute; the bank is ~390 MB) ...")
    print(codriver.extract(game, args.voices).splitlines()[-1])


def cmd_tts_voice(args: argparse.Namespace) -> None:
    from . import tts

    try:
        import piper  # noqa: F401
    except ImportError:
        raise SystemExit("needs piper-tts (Linux): uv run --extra gui acr-map-generator tts-voice") from None
    if args.list:
        print("\n".join(tts.available()))
        return
    voices = args.voices or list(tts.DEFAULT_VOICES)
    print(f"fetching {', '.join(voices)} into {tts.TTS_DIR} (about 60 MB each) ...")
    fetched = tts.download(voices)
    print(f"fetched: {', '.join(fetched) or 'none (all there already)'}")
    for v in tts.installed():
        print(f"  {v['name']} ({v['lang']})")


def main() -> None:
    ap = argparse.ArgumentParser(prog="acr-map-generator", description="Rally stages for ACR from open geodata.")
    sub = ap.add_subparsers(dest="command", required=True)
    steps = [s.name for s in pipeline.STEPS]

    p = sub.add_parser("new", help="create <location>/<stage>/<stage>.toml from the template")
    p.add_argument("stage", help="stage id: <location>_<stage>, e.g. la_fauge_ss4")
    p.add_argument("--location", help="the location (folder) when the id alone does not tell it")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser(
        "import-route", help="a stage's route, timing and surfaces from a GPX / KML / KMZ / GeoJSON file"
    )
    p.add_argument(
        "args",
        nargs="+",
        metavar="[ID] FILE",
        help="stage id and route file (.kml, .kmz, .gpx, .geojson); with --all only the file",
    )
    p.add_argument("--all", action="store_true", help="every stage of the file (one per folder), as <location>_<code>")
    p.add_argument("--location", help="location name for new stage files (default with --all: the file's own name)")
    p.add_argument("--prefix", help="with --all: stage id prefix (default: the location name as an id)")
    p.add_argument("--country", help="ISO country for new stage files (default: from the position where possible)")
    g = p.add_mutually_exclusive_group()
    g.add_argument(
        "--pick", "--line", dest="pick", help="stage line when the file has several: stage code, name or number"
    )
    g.add_argument("--points", action="store_true", help="follow the file's points in order instead of a line")
    p.add_argument("--reverse", action="store_true", help="drive the line the other way")
    p.add_argument(
        "--surface",
        choices=SURFACE_NAMES,
        help="one surface for the whole stage when the file has no surface placemark (default: from OSM)",
    )
    p.add_argument(
        "--gravel",
        choices=[n for n in SURFACE_NAMES if n.startswith("Gravel")],
        default="GravelHard",
        help="surface for unpaved roads when the surfaces come from OSM (default GravelHard)",
    )
    p.add_argument("--crs", help="working CRS for a new stage, e.g. EPSG:2154 (default: from the location)")
    p.add_argument("--roads", help="OSM roads GeoJSON in the working CRS instead of fetching (offline)")
    p.add_argument("--dry-run", action="store_true", help="print the stage file instead of writing it")
    p.set_defaults(func=cmd_import_route)

    p = sub.add_parser("validate", help="check a stage file")
    p.add_argument("stage")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("build", help="run every out-of-date step for a stage")
    p.add_argument("stage")
    p.add_argument("--to", action="append", choices=steps, help="stop after this step (with what it needs)")
    p.add_argument("--only", action="append", choices=steps, help="run just this step, even if up to date")
    p.add_argument("--force", action="store_true", help="rebuild every step even if up to date")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("status", help="per-step state of a stage")
    p.add_argument("stage")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_status)

    sub.add_parser("list", help="all stages and how far they are built").set_defaults(func=cmd_list)

    p = sub.add_parser("stage-ir", help="one-off Stage IR export (sections) outside the configured variants")
    p.add_argument("stage")
    p.add_argument("--from-m", type=float, help="section start (m along the stage)")
    p.add_argument("--to-m", type=float, help="section finish (m along the stage)")
    p.add_argument("--fit-host", action="store_true", help="longest section that fits the host level")
    p.add_argument("--id", help="IR id")
    p.set_defaults(func=cmd_stage_ir)

    p = sub.add_parser("preview", help="hillshade PNG with roads, route and centreline")
    p.add_argument("stage")
    p.set_defaults(func=cmd_preview)

    p = sub.add_parser(
        "codriver-voice",
        help="extract the co-driver's recorded calls from your Assetto Corsa Rally install (for the app's 3D drive)",
    )
    p.add_argument("--game", help="the game's folder (found in the Steam libraries if not given)")
    p.add_argument("--voices", default="3,4,5", help="voices to extract (default: the English ones, 3,4,5), or all")
    p.add_argument("--list", action="store_true", help="only list the voices in the bank")
    p.set_defaults(func=cmd_codriver_voice)

    p = sub.add_parser(
        "tts-voice",
        help="fetch Piper voices for the co-driver in the app's 3D drive on Linux (into tts/ in the app data folder)",
    )
    p.add_argument(
        "voices",
        nargs="*",
        help="voices, e.g. en_GB-cori-high (default: en_GB-northern_english_male-medium); each under its model card's licence",
    )
    p.add_argument("--list", action="store_true", help="only list the English voices Piper has")
    p.set_defaults(func=cmd_tts_voice)

    p = sub.add_parser("sources", help="list data providers")
    p.add_argument("kind", nargs="?", choices=registry.KINDS)
    p.set_defaults(func=cmd_sources)

    args = ap.parse_args()
    migrate_old_work()
    args.func(args)


def migrate_old_work() -> None:
    """0.2.0 work in the source tree (locations/, data/, out/, local/) moved into projects, once (core/migrate.py)."""
    from .core import migrate

    if migrate.needed():
        migrate.migrate_all()
