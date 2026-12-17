using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages): the strips (VisualObjects.Strips.cs: tape) in Visuals.Build.
internal static partial class Visuals
{
    /// Whether the IR has strips with their texture, so the texture and MIC writer is made for them too.
    static bool HasStrips(StageBuild.Ir ir) =>
        ir.Objects?["templates"] is JsonObject t && t.Any(kv => kv.Value?["acr_strip"]?["texture"] is JsonValue v && File.Exists(StripFile(ir, v.GetValue<string>())));

    static string StripFile(StageBuild.Ir ir, string rel) => Path.Combine(ir.Dir, rel.Replace('/', Path.DirectorySeparatorChar));

    /// The strip sections, each with its texture (a path in the Stage IR folder) through a generated MIC, else the given
    /// flat colour.
    static void AddStripSections(StageBuild.Ir ir, Dictionary<string, ProcMesh.Section> objSecs, List<ProcMesh.Section> sections, List<int> mats,
                                 JsonArray sectionNames, Dr2Materials? dr2, Func<string, string, int> matPath, int flat, JsonObject objRep)
    {
        foreach (var (key, s) in objSecs.Where(kv => kv.Key.StartsWith(VisualObjects.StripPrefix) && kv.Value.Idx.Count > 0).OrderBy(kv => kv.Key))
        {
            var rel = key[VisualObjects.StripPrefix.Length..];
            var file = StripFile(ir, rel);
            var name = "strip_" + Path.GetFileNameWithoutExtension(rel);
            bool textured = dr2 is not null && File.Exists(file);
            sections.Add(s); sectionNames.Add(StripSection + key[VisualObjects.StripPrefix.Length..]);
            mats.Add(textured ? matPath(dr2!.Mic(name, dr2.TextureFromFile(file, name)), "MaterialInstanceConstant") : flat);
            objRep[key] = $"{s.Idx.Count / 3} triangles, " + (textured ? $"{rel} through a MIC" : dr2 is null ? "flat (no MIC writer)" : $"flat ({rel} not found)");
        }
    }

    /// Their section names: not checked against the road corridor (Visuals.Check).
    const string StripSection = "objects:" + VisualObjects.StripPrefix;
}
