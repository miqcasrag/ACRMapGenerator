using System.Numerics;
using System.Text.Json.Nodes;
using CUE4Parse.MappingsProvider;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): a template with `acr_strip` and `acr_tape` {poles, ties, material, tension}
/// (ACRMapGenerator's red and white tape): the game's own tape, which waves and breaks when a car runs into it, instead
/// of a band drawn still.
///
/// The game's stages (Hafren South has 636) stretch one BC_NarrowTapeActor_C between two poles, TapePoleActor actors:
/// its TapeComponent is attached to the first pole's mesh and, by AttachEndToActor, to the second's, so both ends go
/// with the poles when they fall. The length at rest is the distance times 1.2 - 0.4 tension (the blueprint's
/// Min/MaxTapeTensionLengthPercentage). Here the knock_over instances a tape names as its poles become TapePoleActor
/// instead of BC_PhysicsActor_C, and each two neighbours get a tape, with the exports, properties and native data of
/// Hafren's (cell BV7Q2G4FSCIY1Q41JK32W2AKJ). The level's BC_TapesManager_C is the host's.
///
/// A tape whose poles are not all actors (no placing by reference, a pole outside the physics bounds) is drawn as the
/// strip it also is (VisualObjects.Strips.cs).
internal sealed partial class GameMeshInstances
{
    const string TapePackage = "/Game/Data/Environments/Common/BC_NarrowTapeActor", TapeClass = "BC_NarrowTapeActor_C";
    const string PoleClass = "TapePoleActor", PoleActor = "AcrMgTapePole", TapeActor = "AcrMgTape";
    const int TapePoints = 11;   // as Hafren's
    const double Slack = 1.2, Taut = 0.8;   // the blueprint's length over distance at tension 0 and 1

    sealed record Tape(string Template, string[] Poles, V3[] Ties, string Material, double Tension);
    readonly List<Tape> _tapes = new();
    readonly HashSet<string> _knockIds = new(), _poleIds = new();
    readonly Dictionary<string, (int actor, int comp, double[] m)> _poles = new();   // written: an instance's actor, its mesh and place

    /// Takes a tape (after its poles were offered); false: its poles are not all the game's, draw it as a strip. ue: the
    /// template's frame to UE cm.
    public bool TakeTape(string template, JsonNode tape, Func<Vector3, V3> ue)
    {
        var poles = tape["poles"]!.AsArray().Select(p => p!.GetValue<string>()).ToArray();
        var ties = tape["ties"]!.AsArray().Select(p => ue(new Vector3(p![0]!.GetValue<float>(), p[1]!.GetValue<float>(), p[2]!.GetValue<float>()))).ToArray();
        if (ties.Length != poles.Length) throw new InvalidDataException($"{template}: acr_tape has {poles.Length} poles and {ties.Length} ties");
        if (poles.Length < 2 || !poles.All(_knockIds.Contains)) return false;
        _poleIds.UnionWith(poles);
        _tapes.Add(new(template, poles, ties, tape["material"]!.GetValue<string>(), tape["tension"]!.GetValue<double>()));
        return true;
    }

    /// One BC_NarrowTapeActor_C between each two neighbouring poles; the report (null: no tape), the actors added.
    JsonArray? WriteTapes(LegacyPackage cell, Props props, int level, List<int> actors)
    {
        if (_tapes.Count == 0) return null;
        foreach (var name in new[] { TapeActor, "Tape" }) cell.AddExportName(name);
        int Package(string path) => cell.FindOrAddImport("/Script/CoreUObject", "Package", 0, path);
        int bp = Package(TapePackage), actorClass = cell.FindOrAddImport("/Script/Engine", "BlueprintGeneratedClass", bp, TapeClass);
        int actorCdo = cell.FindOrAddImport(TapePackage, TapeClass, bp, "Default__" + TapeClass);
        int tapeClass = cell.FindOrAddImport("/Script/CoreUObject", "Class", Package("/Script/acr"), "TapeComponent");
        int template = cell.FindOrAddImport("/Script/acr", "TapeComponent", actorCdo, "Tape");
        var list = new JsonArray();
        foreach (var t in _tapes)
        {
            int material = cell.FindOrAddImport("/Script/Engine", MaterialClass(t.Material), Package(t.Material), t.Material[(t.Material.LastIndexOf('/') + 1)..]);
            for (int k = 0; k + 1 < t.Poles.Length; k++)
            {
                var (a, b) = (_poles[t.Poles[k]], _poles[t.Poles[k + 1]]);
                var span = t.Ties[k + 1] - t.Ties[k];
                if (span.Length < 1) continue;
                int actor = cell.AddExport(actorClass, actorCdo, level + 1, TapeActor, list.Count + 1, 0x8, false, []);
                int comp = cell.AddExport(tapeClass, template, actor, "Tape", 0, 0x40008, false, 
                                          props.TapeMesh(material, a.comp, b.actor, Local(a.m, t.Ties[k], 1), Local(b.m, t.Ties[k + 1], 1), Local(a.m, span, 0), t.Tension));
                cell.SetExportData(actor - 1, props.TapeActorData(comp, $"{t.Template}_{k}"));
                cell.SetExportDeps(actor - 1, [], [comp], [actorClass, actorCdo, template], [level + 1]);
                cell.SetExportDeps(comp - 1, [], [b.actor, material, a.comp], [template, tapeClass], [actor]);
                actors.Add(actor - 1);
                list.Add(new JsonObject { ["export"] = cell.ExportName(actor - 1), ["template"] = t.Template, ["from"] = t.Poles[k], ["to"] = t.Poles[k + 1] });
            }
        }
        return list;
    }

    /// A point (w 1) or a vector (w 0) of UE in an instance's own frame: its turn's inverse is its transpose (poles are
    /// not scaled).
    static V3 Local(double[] m, V3 v, int w)
    {
        double x = v.X - w * m[12], y = v.Y - w * m[13], z = v.Z - w * m[14];
        return new(x * m[0] + y * m[1] + z * m[2], x * m[4] + y * m[5] + z * m[6], x * m[8] + y * m[9] + z * m[10]);
    }

    sealed partial class Props
    {
        /// A pole's PhysicsActorComponent (TapePoleActor's own, not a blueprint's): no properties, two empty int32.
        public byte[] PoleComponent() => [.. new Block(this, "PhysicsActorComponent").Bytes(), .. new byte[8]];

        public byte[] PoleActorData(int phys, int comp, string id) => ActorData(id, PoleClass,
            new(Slot(PoleClass, "PhysicsActorComponent", "ObjectProperty").slot, I32(phys)), new(Slot(PoleClass, "StaticMeshComponent", "ObjectProperty").slot, I32(comp)),
            new(Slot(PoleClass, "RootComponent", "ObjectProperty").slot, I32(comp)));

        public byte[] TapeActorData(int comp, string id) => ActorData(id, "BC_NarrowTapeActor",
            new(Slot(TapeClass, "TapeComponent", "ObjectProperty").slot, I32(comp)), new(Slot(TapeClass, "RootComponent", "ObjectProperty").slot, I32(comp)));

        /// The tape tied at `at` of the first pole's mesh and at `end` of the second's actor, span between them (the
        /// first's frame): its points where they hang before the game has moved them.
        public byte[] TapeMesh(int material, int attach, int endActor, V3 at, V3 end, V3 span, double tension)
        {
            var points = Enumerable.Range(0, TapePoints).Select(i => span * (i / (TapePoints - 1.0))).SelectMany(v => new[] { (float)v.X, (float)v.Y, (float)v.Z });
            return [.. new Block(this, "TapeComponent")
                .Set("InitialParticlesPositions", "ArrayProperty", [.. I32(TapePoints), .. points.SelectMany(BitConverter.GetBytes)])
                .Set("AttachEndToActor", "ObjectProperty", I32(endActor)).Set("AttachEndToPathToComponent", "StrProperty", Str("StaticMeshComponent0"))
                .Set("EndLocation", "StructProperty", Doubles(end.X, end.Y, end.Z)).Set("TapeTension", "FloatProperty", BitConverter.GetBytes((float)tension))
                .Set("TapeLength", "FloatProperty", BitConverter.GetBytes((float)(span.Length * (Slack + (Taut - Slack) * tension))))
                .Set("AutoTileMaterialSize", "StructProperty", Doubles(300, 40)).Set("bAutoTileMaterial", "BoolProperty", [1])
                .Set("OverrideMaterials", "ArrayProperty", Ints([material])).Set("AttachParent", "ObjectProperty", I32(attach))
                .Set("RelativeLocation", "StructProperty", Doubles(at.X, at.Y, at.Z)).Bytes(), .. new byte[8]];
        }
    }

    // ---------------- offline check (stage-check) ----------------

    /// Reads the tapes back: each in the level, tied to its two poles where the IR ties it, its points from one to the other.
    static int CheckTapes(LegacyPackage cell, StageBuild.Ir ir, Props props, JsonNode report, HashSet<int> inLevel, Func<Vector3, V3> ue, TextWriter w)
    {
        if (report["tapes"] is not JsonArray listed) return 0;
        var exports = Enumerable.Range(0, cell.ExportCount).ToList();
        var actors = exports.Where(e => cell.ExportClass(e) == TapeClass).ToDictionary(cell.ExportName);
        var children = exports.ToLookup(cell.ExportOuter);
        var poles = report["list"]!.AsArray().ToDictionary(x => x!["id"]!.GetValue<string>(), x => x!["export"]!.GetValue<string>());
        var place = ir.Objects["instances"]!.AsArray().Where(i => ir.Objects["templates"]![i!["template"]!.GetValue<string>()]?["acr_tape"] is not null)
            .ToDictionary(i => i!["template"]!.GetValue<string>(), i => ObjectColliders.Trs(i!["transform"]));
        double worst = 0;
        var problems = new List<string>();
        foreach (var x in listed)
        {
            string name = x!["export"]!.GetValue<string>(), template = x["template"]!.GetValue<string>(), from = x["from"]!.GetValue<string>(), to = x["to"]!.GetValue<string>();
            if (!actors.TryGetValue(name, out int a) || !inLevel.Contains(a + 1) || children[a + 1].ToList() is not [int c]) { problems.Add($"{name}: not in the level with its tape"); continue; }
            var d = cell.GetExportData(c);
            int p = 0;
            var at = new Dictionary<int, int>();   // slot -> where its value is
            foreach (var s in Unv.ReadHeader(d, ref p)) { at[s.Index] = p; if (!s.Zero) p += props.TapeValueSize(s.Index, d, p); }
            if (p + 8 != d.Length) { problems.Add($"{name}: {d.Length - p} bytes after its properties"); continue; }
            int At(string prop) => at[props.SlotAny("TapeComponent", prop)];
            V3 D(int o) => new(BitConverter.ToDouble(d, o), BitConverter.ToDouble(d, o + 8), BitConverter.ToDouble(d, o + 16));
            int parent = BitConverter.ToInt32(d, At("AttachParent")) - 1, end = BitConverter.ToInt32(d, At("AttachEndToActor")) - 1, last = At("InitialParticlesPositions") + 4 + 12 * (TapePoints - 1);
            if (cell.ExportName(end) != poles[to] || cell.ExportName(cell.ExportOuter(parent) - 1) != poles[from]) { problems.Add($"{name}: not tied to {from} and {to}"); continue; }
            double[] A = Compose(ReadTrs(props, cell.GetExportData(parent))), B = Compose(ReadTrs(props, cell.GetExportData(children[end + 1].Single(e => cell.ExportClass(e) == SmcClass))));
            var tape = ir.Objects["templates"]![template]!["acr_tape"]!;
            var ids = tape["poles"]!.AsArray().Select(i => i!.GetValue<string>()).ToList();
            V3 Tie(string id) { var t = tape["ties"]![ids.IndexOf(id)]!; return ue(Vector3.Transform(new(t[0]!.GetValue<float>(), t[1]!.GetValue<float>(), t[2]!.GetValue<float>()), place[template])); }
            V3 r = D(At("RelativeLocation")), q = D(At("EndLocation")), l = new(BitConverter.ToSingle(d, last), BitConverter.ToSingle(d, last + 4), BitConverter.ToSingle(d, last + 8));
            worst = new[] { worst, (Apply(A, r.X, r.Y, r.Z) - Tie(from)).Length, (Apply(B, q.X, q.Y, q.Z) - Tie(to)).Length, (Apply(A, r.X + l.X, r.Y + l.Y, r.Z + l.Z) - Tie(to)).Length }.Max();
        }
        bool ok = problems.Count == 0 && worst <= 1 && actors.Count == listed.Count;
        w.WriteLine($"{Advisory.Verdict(ok, "tape", out var bad)} tape the car breaks: {listed.Count - problems.Count} of {listed.Count} lengths in the level, tied to their two poles as the IR has them " +
                    $"(max {worst:0.###} cm)" + (problems.Count > 0 ? $"; {string.Join("; ", problems.Take(5))}" : ""));
        return bad ? 1 : 0;
    }

    sealed partial class Props
    {
        /// The size of a value of TapeMesh's.
        public int TapeValueSize(int slot, byte[] d, int p) => slot switch
        {
            _ when slot == SlotAny("TapeComponent", "InitialParticlesPositions") => 4 + 12 * BitConverter.ToInt32(d, p),
            _ when slot == SlotAny("TapeComponent", "AttachEndToPathToComponent") => 4 + BitConverter.ToInt32(d, p),
            _ when slot == SlotAny("TapeComponent", "OverrideMaterials") => 4 + 4 * BitConverter.ToInt32(d, p),
            _ when slot == SlotAny("TapeComponent", "EndLocation") || slot == SlotAny("TapeComponent", "RelativeLocation") => 24,
            _ when slot == SlotAny("TapeComponent", "AutoTileMaterialSize") => 16,
            _ when slot == SlotAny("TapeComponent", "bAutoTileMaterial") => 1,
            _ => 4,
        };
    }
}
