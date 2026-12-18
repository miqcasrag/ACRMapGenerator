using System.Text.Json.Nodes;
using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Assets.Exports.Texture;

namespace AcrRef;

/// fork extension, IR stages: a road look the game has no road of: a dirt road. Its [textured.<style>] in config/visuals.toml names
/// three of the game's soils (soil_texture_1 the wheel tracks, _2 the loose middle and sides, _3 the outermost edge) and how
/// they are drawn (soil_<parameter of the material>, as many of its components as given; the others stay). stage-build writes a copy of the gravel
/// road of [dr2_textures] soil_mic_template with them (Dr2Materials.SoilMic), one for each style the stage is drawn in, and
/// the look's `road` becomes that copy: its stretches (RoadLooks) and the worn strip beside them (RoadEdges, a child of
/// `road`) show the same soil. Where a texture or one of its maps is not in the game, the look keeps its `road`, with a message.
internal static class RoadSoil
{
    const string Key = "soil_", TextureKey = "soil_texture_";
    static readonly string[] Parts = ["BaseColor", "Packed", "Normal"];   // of Layer1_ to Layer3_

    static bool Has(Toml cfg, string section) => cfg[section].ContainsKey(TextureKey + "1");

    /// Whether the stage has a stretch in such a look, so needs the material writer.
    public static bool Used(StageBuild.Ir ir, Visuals.Options opt, Toml cfg)
    {
        if (!opt.Textured || opt.Dr2On("road")) return false;
        JsonNode? stage = ir.Json;
        var styles = (stage?["surface_segments"] as JsonArray ?? []).Select(x => x?["style"]?.GetValue<string>()?.ToLowerInvariant()).OfType<string>();
        return Has(cfg, "textured") || styles.Concat(RoadLooks.Parse(opt.RoadStyles).Values).Any(st => Has(cfg, "textured." + st));
    }

    /// The three textures and the parameters of a look's config.
    internal static (string[] textures, SortedDictionary<string, float[]> values) Read(Toml cfg, string section = "textured")
    {
        var textures = Enumerable.Range(1, 3).Select(i => cfg.Str(section, TextureKey + i)).ToArray();
        var values = new SortedDictionary<string, float[]>(StringComparer.Ordinal);
        foreach (var (k, v) in cfg[section])
            if (k.StartsWith(Key) && !k.StartsWith(TextureKey)) values[k[Key.Length..]] = v is object[] a ? a.Select(Convert.ToSingle).ToArray() : [Convert.ToSingle(v)];
        return (textures, values);
    }

    /// The soils' materials written, and each look's `road` in its config set to its own. roads: every look with its section's name.
    public static void Apply(Visuals.Options opt, IEnumerable<(string style, string section, Toml cfg)> roads, Dr2Materials? dr2, Func<DefaultFileProvider>? openGame, JsonObject report)
    {
        var soils = roads.Where(r => Has(r.cfg, "textured")).Select(r => (r.style, r.section, r.cfg, soil: Read(r.cfg))).ToList();
        if (soils.Count == 0 || opt.Dr2On("road") || dr2 is null || openGame is null) return;
        var all = soils.SelectMany(s => s.soil.textures).Distinct().ToList();
        var why = new JsonObject(); Dictionary<string, NativeGround.ReliefMaps?> maps;
        using (var game = openGame())
        {
            maps = NativeGround.FindReliefMaps(all, game, why);
            foreach (var t in all) if (Bad(game, t) is { } bad) { maps[t] = null; why[t] = bad; }
        }
        var rep = new JsonObject();
        foreach (var (style, section, cfg, (textures, values)) in soils)
        {
            if (textures.FirstOrDefault(t => maps[t] is null) is { } missing)
            {
                Console.WriteLine($"WARNING: visuals: road look {style}: {missing} not usable ({why[missing]}): drawn as {cfg.Str("textured", "road")}");
                continue;
            }
            var path = dr2.SoilMic("road_" + style, textures.Select(t => (t, maps[t]!)).ToList(), values);
            cfg.Set("textured", "road", path);
            rep[style] = new JsonObject
            {
                ["section"] = section, ["material"] = path,
                ["textures"] = new JsonArray([.. textures.SelectMany(t => new[] { t, maps[t]!.Orm, maps[t]!.Normal }).Select(t => (JsonNode?)t)]),
                ["values"] = new JsonObject(values.Select(v => KeyValuePair.Create(v.Key, (JsonNode?)new JsonArray([.. v.Value.Select(x => (JsonNode?)x)])))),
            };
            Console.WriteLine($"visuals: road look {style}: {string.Join(", ", textures.Select(Name))}");
        }
        if (rep.Count > 0) report["road_soil"] = rep;
    }

    static string? Bad(DefaultFileProvider game, string path)
    {
        var file = GameMesh.PackagePath(path);
        if (!game.Files.ContainsKey(file)) return $"{path}: not in the game files";
        try { return game.LoadPackage(file).GetExports().OfType<UTexture2D>().FirstOrDefault()?.PlatformData is { VTData: null, Mips.Length: > 0 } ? null : $"{path}: not an ordinary texture"; }
        catch (Exception e) { return $"{path}: {e.GetType().Name} {e.Message}"; }
    }

    internal static string Name(string path) => path[(path.LastIndexOf('/') + 1)..];

    /// Where a parameter's value is in a material instance's export data; -1: not there.
    static int At(LegacyPackage pkg, string parameter)
    {
        if (pkg.FindName(parameter) is not (var name and >= 0)) return -1;
        var key = new byte[13]; BitConverter.GetBytes(name).CopyTo(key, 0); key[8] = 2; key.AsSpan(9).Fill(0xFF);
        return pkg.GetExportData(0).AsSpan().IndexOf(key) is var p and >= 0 ? p + key.Length : -1;
    }

    /// What is not in a written SoilMic as asked, read back from its file: empty if all is. textures: each layer's colour, _L and _N.
    /// A texture another container holds has no name after a round trip of ours alone: only its numbers are compared then.
    internal static List<string> Problems(string file, string path, IReadOnlyList<string> textures, IEnumerable<KeyValuePair<string, float[]>> values)
    {
        var pkg = new LegacyPackage(file); var data = pkg.GetExportData(0); var bad = new List<string>();
        if (pkg.PackageName != path || pkg.ExportCount != 1 || pkg.ExportName(0) != Name(path) || pkg.ExportClass(0) != "MaterialInstanceConstant") bad.Add("not a material of that name");
        if (pkg.Names.GroupBy(n => n).FirstOrDefault(g => g.Count() > 1) is { } twice) bad.Add($"the name {twice.Key} twice");
        for (int i = 0; i < textures.Count; i++)
        {
            string parameter = $"Layer{i / 3 + 1}_{Parts[i % 3]}";
            int at = At(pkg, parameter), import = at < 0 ? 0 : -BitConverter.ToInt32(data, at) - 1;
            if (at < 0 || import < 0 || import >= pkg.ImportCount) { bad.Add($"{parameter}: no texture"); continue; }
            if (pkg.ImportName(import) is "UnknownExport") continue;
            string drawn = pkg.ImportName(-pkg.ImportOuter(import) - 1);
            if (drawn != textures[i] || pkg.ImportName(import) != Name(textures[i]) || pkg.ImportClassName(import) != "Texture2D") bad.Add($"{parameter} is {drawn}, not {textures[i]}");
        }
        foreach (var (parameter, want) in values)
            if (At(pkg, parameter) is var at && (at < 0 || want.Where((x, i) => BitConverter.ToSingle(data, at + i * 4) != x).Any())) bad.Add($"{parameter} is not {string.Join(", ", want)}");
        return bad;
    }

    /// The cell's check: each soil's material as the report has it, on its look's road, and the parent of the strips beside it.
    public static int Check(LegacyPackage cell, TextWriter w, JsonNode? visualsReport, string? root)
    {
        if (visualsReport?["road_soil"] is not JsonObject soils || root is null) return 0;
        string File(string package) => Path.Combine(root, "acr", "Content", package["/Game/".Length..].Replace('/', Path.DirectorySeparatorChar) + ".uasset");
        var names = (visualsReport["sections"] as JsonArray ?? []).Select(x => x!.GetValue<string>()).ToList();
        int e = Enumerable.Range(0, cell.ExportCount).Where(i => cell.ExportClass(i) == "ProceduralMeshComponent").MaxBy(i => cell.GetExportData(i).Length);
        var mesh = ProcMesh.Parse(cell.GetExportData(e), e);
        string Mic(int i) => BitConverter.ToInt32(mesh.Data, mesh.Slots[7].at + 4 + 4 * i) is var m and < 0 ? cell.ImportName(-cell.ImportOuter(-m - 1) - 1) : "";
        // the look a strip is of: the longest that fits ("gravel_dirt_dark", not "gravel_dirt"); "gravel" beside the ground "dirt_0" is none
        string? StyleOf(string strip) => soils.Select(s => s.Key).Where(s => strip.StartsWith($"road:verge_{s}_") && !strip[($"road:verge_{s}_".Length)..].All(char.IsDigit)).MaxBy(s => s.Length);
        int failures = 0;
        foreach (var (style, soil) in soils)
        {
            string path = soil!["material"]!.GetValue<string>(), section = soil["section"]!.GetValue<string>();
            var problems = System.IO.File.Exists(File(path))
                ? Problems(File(path), path, soil["textures"]!.AsArray().Select(x => x!.GetValue<string>()).ToList(),
                           soil["values"]!.AsObject().Select(v => KeyValuePair.Create(v.Key, v.Value!.AsArray().Select(x => Convert.ToSingle(x!.ToJsonString(), System.Globalization.CultureInfo.InvariantCulture)).ToArray())))
                : [$"no {path}"];
            if (names.IndexOf(section) is not (var at and >= 0) || Mic(at) != path) problems.Add($"section {section} is drawn in another material");
            int strips = 0;
            for (int i = 0; i < names.Count; i++)
            {
                if (StyleOf(names[i]) != style) continue;
                strips++;
                var strip = System.IO.File.Exists(File(Mic(i))) ? new LegacyPackage(File(Mic(i))) : null;
                if (strip is null || !Enumerable.Range(0, strip.ImportCount).Any(k => strip.ImportName(k) == path)) problems.Add($"{names[i]} is not a child of it");
            }
            w.WriteLine($"{(problems.Count == 0 ? "PASS" : "FAIL")} visuals: road look {style}: {Name(path)} with its three soils and their values on {section} and {strips} strips beside it" +
                        (problems.Count > 0 ? $": {string.Join("; ", problems.Take(5))}" : ""));
            if (problems.Count > 0) failures++;
        }
        return failures;
    }

    /// stage-selftest: every soil look of the config written and read back, a strip as its child, and that a wrong layer is seen.
    public static void SelfTest(string legacy, string visualsCfg, Action<bool, string> check)
    {
        var cfg = Toml.Load(visualsCfg);
        var styles = cfg.Sections().Where(s => s.StartsWith("textured.") && Has(cfg, s)).ToList();
        if (styles.Count == 0) return;
        var tmp = Directory.CreateTempSubdirectory("acr-ref-soil-").FullName;
        try
        {
            var dr2 = new Dr2Materials(cfg, tmp, legacy, tmp, "/Game/AcrMg/SelfTest");
            string File(string package) => Path.Combine(tmp, "acr", "Content", package["/Game/".Length..] + ".uasset");
            static NativeGround.ReliefMaps Maps(string t) => t[..(t.LastIndexOf('_') + 1)] is var stem ? new(stem + "L", stem + "N") : null!;
            foreach (var section in styles)
            {
                var (textures, values) = Read(cfg, section); string style = section["textured.".Length..];
                var path = dr2.SoilMic("road_" + style, textures.Select(t => (t, Maps(t))).ToList(), values);
                var want = textures.SelectMany(t => new[] { t, Maps(t).Orm, Maps(t).Normal }).ToList();
                var problems = Problems(File(path), path, want, values);
                var strip = new LegacyPackage(File(dr2.EdgeRoadMic("edge_" + style, path, [1, 1, 1, 1], 1, new(textures[0], Maps(textures[0]), 4))));
                if (!Enumerable.Range(0, strip.ImportCount).Any(i => strip.ImportName(i) == Name(path) && strip.ImportName(-strip.ImportOuter(i) - 1) == path)) problems.Add("the strip is not its child");
                // and that the check sees two layers the wrong way round
                if (Problems(File(path), path, [.. want.Skip(3).Take(3), .. want.Take(3), .. want.Skip(6)], values).Count != 6) problems.Add("two layers changed round are not seen");
                check(problems.Count == 0, $"road look {style}: written and read back, {values.Count} values and {string.Join(", ", textures.Select(Name))}" + (problems.Count > 0 ? $": {string.Join("; ", problems.Take(5))}" : ""));
            }
        }
        finally { Directory.Delete(tmp, true); }
    }
}
