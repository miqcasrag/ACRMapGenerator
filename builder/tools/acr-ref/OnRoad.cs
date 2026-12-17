using System.Text.Json.Nodes;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): templates with `on_road: true` (ACRMapGenerator's rally day: a chicane's bales, cones,
/// tape across a side road). Where the builder leaves out what reaches into the road corridor (ObjectColliders' shapes,
/// VisualObjects' meshes), these stand where the IR puts them: somebody placed them there on purpose. The checks of
/// stage-check that nothing stands on the road skip what is within Reach of one of their instances. No such template
/// (DR2 stages, other IRs): nothing changes.
internal sealed class OnRoad
{
    const double Reach = 400, Cell = 400;   // cm: an ambulance's half length and a little

    readonly HashSet<string> _templates = new();
    readonly Dictionary<(long, long), List<(double x, double y)>> _at = new();

    public static bool Template(JsonNode? tpl) => tpl?["on_road"] is JsonValue v && v.TryGetValue<bool>(out var on) && on;

    public bool Has(string template) => _templates.Contains(template);

    public OnRoad(JsonNode? objects, StageBuild.Placement pl)
    {
        foreach (var (name, tpl) in objects?["templates"] as JsonObject ?? [])
            if (Template(tpl)) _templates.Add(name);
        if (_templates.Count == 0) return;
        foreach (var inst in objects!["instances"]!.AsArray())
        {
            if (!_templates.Contains(inst!["template"]!.GetValue<string>())) continue;
            var o = ObjectColliders.Trs(inst["transform"]).Translation;
            var u = pl.ToUe([o.X, o.Y, o.Z]);
            var key = Key(u.X, u.Y);
            if (!_at.TryGetValue(key, out var l)) _at[key] = l = new();
            l.Add((u.X, u.Y));
        }
    }

    static (long, long) Key(double x, double y) => ((long)Math.Floor(x / Cell), (long)Math.Floor(y / Cell));

    /// Whether a point (UE cm) is within Reach of an instance that may stand on the road.
    public bool Near(double x, double y)
    {
        if (_at.Count == 0) return false;
        var (kx, ky) = Key(x, y);
        for (long i = kx - 1; i <= kx + 1; i++)
            for (long j = ky - 1; j <= ky + 1; j++)
                if (_at.TryGetValue((i, j), out var l))
                    foreach (var (ox, oy) in l)
                        if ((x - ox) * (x - ox) + (y - oy) * (y - oy) <= Reach * Reach) return true;
        return false;
    }
}

internal static partial class VisualObjects
{
    sealed partial record Mesh
    {
        public bool OnRoad { get; init; }   // its template's on_road: not kept out of the road corridor (MeshDepth)
    }

    /// The meshes of the on_road templates, marked.
    static void MarkOnRoad(JsonObject templates, Dictionary<string, Mesh> meshes)
    {
        foreach (var (name, tpl) in templates)
            if (OnRoad.Template(tpl) && meshes.TryGetValue(name, out var mesh)) meshes[name] = mesh with { OnRoad = true };
    }
}
