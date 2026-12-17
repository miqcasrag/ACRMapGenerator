# Examples

Each example is a project in a zip, as Export this project makes it: its project file `<location>.acrmg` and one
folder per stage with its route file, its stage file and its pacenotes ([docs/projects.md](../docs/projects.md)).

| Example | |
|---|---|
| [`la_fauge.zip`](la_fauge.zip) | La Fauge, France: four stages with timing points, surface tags, side roads and pacenotes |

The stages of La Fauge:

| Stage | |
|---|---|
| SS1 Maurines | a test of the extremes: its gravel stretch in the middle is hard to drive |
| SS2 Fridefont | the stage worked on in detail: roadside, props (the rally day) and pacenotes changed by hand |
| SS3 Chambon, SS4 | not worked on in detail yet |

## Using one

Unzip it into your projects folder (by default `ACR Map Generator\Projects` in your user folder; the app's Settings
shows where yours is), then open `la_fauge/la_fauge.acrmg` in the app, or build from the command line:

```
uv run acr-map-generator list                      # la_fauge_ss1 … la_fauge_ss4
uv run acr-map-generator build la_fauge_ss1
```

The app's installer has the examples too, in its `examples` folder. An example is a snapshot for reference: what you
change in your copy stays there.

## Adding one

An example is a project you share: export it from the app (Settings, Export this project), which leaves out what is
made again (the stages' `build/` and `stage_ir/`, the downloads, unsaved pacenote edits), put the zip in `examples/`
and add it to the table above with its stages. Leave out of the project before exporting the named pacenote versions
you don't mean to share. Stage files are CC BY-SA 4.0.

A route file you draw yourself over Google imagery should stay on your computer; examples here are drawn over open
data (OpenStreetMap, IGN). How to draw a route file: the wiki page
[Route files](https://github.com/icq4ever/ACRMapGenerator/wiki/Route-files).

## Licence

The stage files are CC BY-SA 4.0, as all stage definitions ([locations/LICENSE](../locations/LICENSE)). The routes
were drawn in ACR Map Generator: the lines and points follow OpenStreetMap roads and IGN LiDAR data (terrain, point
cloud, aerial imagery), so they are © OpenStreetMap contributors, under the
[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), with data from © IGN (Etalab 2.0).
