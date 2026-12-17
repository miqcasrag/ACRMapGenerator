using System.Buffers.Binary;
using System.Text.Json.Nodes;
using CUE4Parse.MappingsProvider;
using CUE4Parse.MappingsProvider.Usmap;

namespace AcrRef;

/// (fork extension, IR stages) What the wheels throw up and the marks they leave, as on the stages the road's gravel is
/// from. Two actors of the persistent level choose them: BC_VehicleParticlesManager_C (WheelSurfaceParticlesConfig: the
/// dust and dirt of each surface) and BC_SkidManager_C (SkidMaterial, and per surface which row of its texture). Hafren's
/// leave all three at their classes' defaults, Wales' dark mud; Elatia and Loutraki set them, and so does this, with the same
/// values, for a road look that names them in config/visuals.toml ([textured.<look>]):
///   wheel_particles = "<WheelSurfaceParticlesConfiguration>"
///   skid_material = "<MaterialInstanceConstant>", skid_gravel_row = its texture's row for gravel
/// One set serves the whole level: that of the longer part of the stage's gravel (Choose). Sets differ in nothing on
/// asphalt. An actor that is not as Hafren's was is left as it is, with a message.
internal static class WheelEffects
{
    const string ParticlesActor = "BC_VehicleParticlesManager_C", ParticlesClass = "VehicleParticlesManager", ParticlesProp = "WheelSurfaceParticlesConfig";
    const string SkidActor = "BC_SkidManager_C", SkidClass = "SkidManager", SkidProp = "SkidMaterial", LayersProp = "SurfaceTypeToSkidLayerSettings";
    const string ParticlesAsset = "WheelSurfaceParticlesConfiguration", GravelKey = "ESurfaceType::ST_HARD_FINE_GRAVEL";

    internal sealed record Set(string? Style, string Particles, string SkidMaterial, int GravelRow);

    /// The set of the look most of the stage's gravel is drawn in (metres by look; null: Hafren's own, a look without one).
    public static Set? Choose(StageBuild.Ir ir, Visuals.Options opt, string visualsCfg)
    {
        if (!ir.FromProducer || !opt.Textured || opt.Dr2On("road")) return null;
        var cfg = Toml.Load(visualsCfg);
        var sets = new Dictionary<string, Set?>();
        Set? Of(string style)
        {
            if (sets.TryGetValue(style, out var known)) return known;
            var keys = cfg["textured." + style];
            return sets[style] = keys.TryGetValue("wheel_particles", out var p) && p is string particles
                && keys.TryGetValue("skid_material", out var m) && m is string material && keys.TryGetValue("skid_gravel_row", out var r) && r is double row
                ? new Set(style, particles, material, (int)row) : null;
        }
        var ofKind = RoadLooks.Parse(opt.RoadStyles);
        var metres = new Dictionary<string, double>();   // "": no set
        JsonNode? stage = ir.Json;
        foreach (var x in stage?["surface_segments"] as JsonArray ?? [])
        {
            if (x is null || RoadLooks.KindOf(x["surface"]?.GetValue<string>()) != "Gravel") continue;
            var style = x["style"]?.GetValue<string>()?.ToLowerInvariant() ?? ofKind.GetValueOrDefault("Gravel") ?? opt.Style;
            var key = style is not null && Of(style) is not null ? style : "";
            metres[key] = metres.GetValueOrDefault(key) + x["to"]!.GetValue<double>() - x["from"]!.GetValue<double>();
        }
        if (metres.Count == 0) return null;
        // looks of one set count together
        var best = metres.GroupBy(kv => kv.Key == "" ? null : Of(kv.Key)! with { Style = null }).MaxBy(g => g.Sum(kv => kv.Value))!;
        return best.Key is null ? null : Of(best.MaxBy(kv => kv.Value).Key);
    }

    static string Name(string path) => path[(path.LastIndexOf('/') + 1)..];

    static int Asset(LegacyPackage pkg, string classPackage, string cls, string path) =>
        pkg.FindOrAddImport(classPackage, cls, pkg.FindOrAddImport("/Script/CoreUObject", "Package", 0, path), Name(path));

    static int Actor(LegacyPackage pkg, string cls)
    {
        var hits = Enumerable.Range(0, pkg.ExportCount).Where(e => pkg.ExportClass(e) == cls && pkg.ExportOuter(e) > 0
            && pkg.ExportName(pkg.ExportOuter(e) - 1) == "PersistentLevel").ToList();
        return hits.Count == 1 ? hits[0] : throw new InvalidDataException($"{hits.Count} {cls} in the level");
    }

    /// How many slots the actor's Blueprint class has before its native class's: the one shift that puts a written slot on
    /// the native class's RootComponent, which every placed actor has.
    static int Shift(List<Unv.Slot> slots, TypeMappings mappings, string native)
    {
        int root = UnvSlots.Find(mappings, native, "RootComponent", "Actor") ?? throw new InvalidDataException($"{native}: not in the mappings");
        var hits = Enumerable.Range(0, 9).Where(b => slots.Any(s => s.Index == b + root && !s.Zero)).ToList();
        return hits.Count == 1 ? hits[0] : throw new InvalidDataException($"{native}: its properties are not where they were ({hits.Count} places)");
    }

    /// The value of a property, or where it would be: its slot, whether it is there, its offset. The values before it are the
    /// Blueprint's own components and the native class's fixed-size ones.
    static (int slot, bool there, int at, List<Unv.Slot> slots, int valuesAt) Find(byte[] d, TypeMappings mappings, string native, string property)
    {
        int p = 0;
        var slots = Unv.ReadHeader(d, ref p);
        int shift = Shift(slots, mappings, native);
        int slot = shift + (UnvSlots.Find(mappings, native, property, native) ?? throw new InvalidDataException($"{native}: no {property} in the mappings"));
        int at = p;
        foreach (var s in slots.Where(s => s.Index < slot && !s.Zero))
            at += s.Index < shift ? 4 : UnvSlots.Locate(mappings, native, s.Index - shift) is var (owner, rel) && owner.Properties.TryGetValue(rel, out var prop)
                && UnvSlots.FixedSize(prop.MappingType) is { } n ? n : throw new InvalidDataException($"{native}: the size of slot {s.Index} is not known here");
        return (slot, slots.Any(s => s.Index == slot), at, slots, p);
    }

    /// The data with the property added; it must not be there yet (then the host is not the one these values were read beside).
    static byte[] With(byte[] d, TypeMappings mappings, string native, string property, byte[] value)
    {
        var (slot, there, at, slots, valuesAt) = Find(d, mappings, native, property);
        if (there) throw new InvalidDataException($"{native}.{property} is set in the host's level already");
        using var ms = new MemoryStream(d.Length + value.Length + 8);
        using var w = new BinaryWriter(ms);
        Unv.WriteHeader(w, slots.Append(new Unv.Slot(slot, false)).OrderBy(s => s.Index).ToList());
        w.Write(d, valuesAt, at - valuesAt);
        w.Write(value);
        w.Write(d, at, d.Length - at);
        return ms.ToArray();
    }

    /// SurfaceTypeToSkidLayerSettings as Elatia and Loutraki write it: what differs from the class's defaults, gravel's entry, with all its
    /// fields; they are the default's but for the row of the texture (2 there).
    static byte[] Layers(int key, int row)
    {
        using var ms = new MemoryStream();
        using var w = new BinaryWriter(ms);
        w.Write(0); w.Write(1);          // no keys removed, one entry
        w.Write(key); w.Write(0);        // FName
        bool zero = row == 0;
        Unv.WriteHeader(w, Enumerable.Range(0, 17).Select(i => new Unv.Slot(i, i == 0 && zero)).ToList());
        if (!zero) w.Write((byte)row);   // TextureVerticalTileIndex
        foreach (var v in new[] { 20f, 200f, 80f, 3f, 50f }) w.Write(v);   // blend distances min, max; speed; wheel width, its blend distance
        w.Write(true);                                                     // bRemapToSnow
        Interval(0.425f, 0.6f);                                            // SnowReampInterval
        foreach (var v in new[] { 0.3f, 10f, 1f, 0.7f, 0.2f, 0.9f }) w.Write(v);   // lateral, longitudinal: threshold, full at, gamma
        w.Write(true);                                                     // bGenerateWeightSkidMarks
        Interval(500, 2500);                                               // WeightSkidLoadInterval
        Interval(0, 0.5f);                                                 // WeightSkidIntensityInterval
        return ms.ToArray();

        void Interval(float min, float max)
        {
            Unv.WriteHeader(w, [new Unv.Slot(0, min == 0), new Unv.Slot(1, false)]);
            if (min != 0) w.Write(min);
            w.Write(max);
        }
    }

    static void Put(LegacyPackage pkg, TypeMappings mappings, Set set)
    {
        int particles = Actor(pkg, ParticlesActor), skid = Actor(pkg, SkidActor);
        // both worked out before either is changed
        _ = With(pkg.GetExportData(particles), mappings, ParticlesClass, ParticlesProp, new byte[4]);
        _ = With(With(pkg.GetExportData(skid), mappings, SkidClass, SkidProp, new byte[4]), mappings, SkidClass, LayersProp, new byte[4]);
        int key = pkg.AddExportName(GravelKey);
        int config = Asset(pkg, "/Script/acr", ParticlesAsset, set.Particles);
        int material = Asset(pkg, "/Script/Engine", "MaterialInstanceConstant", set.SkidMaterial);
        pkg.SetExportData(particles, With(pkg.GetExportData(particles), mappings, ParticlesClass, ParticlesProp, BitConverter.GetBytes(config)));
        pkg.AddExportDep(particles, "CBS", config);
        var d = With(pkg.GetExportData(skid), mappings, SkidClass, SkidProp, BitConverter.GetBytes(material));
        pkg.SetExportData(skid, With(d, mappings, SkidClass, LayersProp, Layers(key, set.GravelRow)));
        pkg.AddExportDep(skid, "CBS", material);
    }

    static TypeMappings Mappings(string usmap) => new FileUsmapTypeMappingsProvider(usmap, StringComparer.OrdinalIgnoreCase).MappingsForGame!;

    /// Sets them in the persistent level of outRoot (the host's when there is none yet); null when the stage keeps Hafren's.
    public static JsonObject? Build(string legacy, string outRoot, StageBuild.Ir ir, Visuals.Options opt, string visualsCfg, string usmap)
    {
        if (Choose(ir, opt, visualsCfg) is not { } set) return null;
        var dest = Path.Combine(outRoot, Scenery.Persistent + ".umap");
        var src = File.Exists(dest) ? dest : HostPaths.Resolve(legacy, Scenery.Persistent);
        var pkg = new LegacyPackage(src);
        try { Put(pkg, Mappings(usmap), set); }
        catch (Exception ex) when (ex is InvalidDataException or NotSupportedException)
        {
            Console.WriteLine($"wheel effects: the host's kept ({ex.Message})");
            return new JsonObject { ["style"] = set.Style, ["skipped"] = ex.Message };
        }
        if (src != dest)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
            foreach (var ext in new[] { ".ubulk", ".uptnl" })
                if (File.Exists(Path.ChangeExtension(src, ext))) File.Copy(Path.ChangeExtension(src, ext), Path.ChangeExtension(dest, ext), true);
        }
        pkg.SaveTo(dest);
        Console.WriteLine($"wheel effects of {set.Style}: {Name(set.Particles)}, {Name(set.SkidMaterial)} row {set.GravelRow}");
        return new JsonObject { ["style"] = set.Style, ["particles"] = set.Particles, ["skid_material"] = set.SkidMaterial, ["skid_gravel_row"] = set.GravelRow };
    }

    /// The level read back: what the two actors name, against the report.
    public static int Check(string root, JsonNode report, string usmap, TextWriter w)
    {
        if (report["skipped"] is { } why) { w.WriteLine($"PASS wheel effects: the host's kept ({why})"); return 0; }
        var set = new Set(null, report["particles"]!.GetValue<string>(), report["skid_material"]!.GetValue<string>(), report["skid_gravel_row"]!.GetValue<int>());
        var problem = Problem(new LegacyPackage(HostPaths.Resolve(root, Scenery.Persistent)), Mappings(usmap), set);
        w.WriteLine(problem is null
            ? $"PASS wheel effects: {Name(set.Particles)} for the dust, {Name(set.SkidMaterial)} row {set.GravelRow} for the marks on gravel, read back from the level's two actors"
            : $"FAIL wheel effects: {problem}");
        return problem is null ? 0 : 1;
    }

    static string? Problem(LegacyPackage pkg, TypeMappings mappings, Set set)
    {
        try
        {
            foreach (var (cls, native, prop, path) in new[] { (ParticlesActor, ParticlesClass, ParticlesProp, set.Particles), (SkidActor, SkidClass, SkidProp, set.SkidMaterial) })
            {
                int e = Actor(pkg, cls);
                var d = pkg.GetExportData(e);
                var (_, there, at, _, _) = Find(d, mappings, native, prop);
                int index = there ? BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(at)) : 0;
                if (index >= 0 || pkg.ImportName(-index - 1) != Name(path) || pkg.ImportOuter(-index - 1) is var o && (o >= 0 || pkg.ImportName(-o - 1) != path))
                    return $"{cls}.{prop} is not {path}";
                if (!pkg.ExportDeps(e).Any(x => x.kind == "CBS" && x.index == index)) return $"{cls} does not wait for {Name(path)}";
            }
            var s = pkg.GetExportData(Actor(pkg, SkidActor));
            var (_, has, layersAt, _, _) = Find(s, mappings, SkidClass, LayersProp);
            int key = pkg.FindName(GravelKey);
            return has && key >= 0 && key < pkg.HeaderField("NamesReferencedFromExportDataCount") && s.AsSpan(layersAt).StartsWith(Layers(key, set.GravelRow))
                ? null : $"{SkidActor}.{LayersProp} is not as written";
        }
        catch (InvalidDataException ex) { return ex.Message; }
    }

    /// stage-selftest: the set put into the host's level and read back from the saved package; every other export is as it was.
    public static string? SelfTest(string levelPath, string usmap)
    {
        var mappings = Mappings(usmap);
        var set = new Set(null, "/Game/Data/Vehicles/Common/DA_WheelSurfaceParticlesConfig_Greece", "/Game/Effects/Vehicles/Skid/MI_Skid_Greece", 4);
        LegacyPackage host = new(levelPath), pkg = new(levelPath);
        Put(pkg, mappings, set);
        var tmp = Path.Combine(Path.GetTempPath(), $"acrref-wheels-{Environment.ProcessId}");
        Directory.CreateDirectory(tmp);
        try
        {
            var file = Path.Combine(tmp, Path.GetFileName(levelPath));
            pkg.SaveTo(file);
            var back = new LegacyPackage(file);
            if (Problem(back, mappings, set) is { } problem) return problem;
            for (int e = 0; e < host.ExportCount; e++)
                if (host.ExportName(e) != back.ExportName(e) || host.ExportClass(e) != back.ExportClass(e)
                    || host.ExportClass(e) is not (ParticlesActor or SkidActor) && !host.GetExportData(e).AsSpan().SequenceEqual(back.GetExportData(e)))
                    return $"export {e + 1} ({host.ExportName(e)}) changed";
            return back.ExportCount == host.ExportCount ? null : "the number of exports changed";
        }
        finally { Directory.Delete(tmp, true); }
    }
}
