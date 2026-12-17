using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages): templates with `on_surface: true` (ACRMapGenerator's loose stones on a gravel road and along an
/// asphalt one): decor that lies on the road itself, low enough to drive over. Where other decor that reaches into the road corridor is left
/// out, theirs is kept, and stage-check expects it there, as long as it is decor (nothing to collide with) and stands at
/// most MaxHeight as placed; higher, it is kept off the road as any decor. Unlike on_road (OnRoad.cs) the checks around
/// it stay on: there are thousands of them, all along the road, and something solid among them is still an error.
internal static class OnSurface
{
    public const double MaxHeight = 15;   // cm, as placed, square to the surface

    public static bool Template(JsonNode? tpl) => Is(tpl, "on_surface") && Is(tpl, "decor")
        && tpl!["bodies"]?.AsArray().Any(b => b?["shapes"]?.AsArray().Count > 0) != true;

    static bool Is(JsonNode? tpl, string flag) => tpl?[flag] is JsonValue v && v.TryGetValue<bool>(out var on) && on;

    /// heightM: the mesh's own, up its axis (m); up: the placing matrix's second row (that axis, scaled).
    public static bool Low(double heightM, Vector3 up) => heightM * up.Length() * 100 <= MaxHeight;
}

internal static partial class VisualObjects
{
    sealed partial record Mesh
    {
        public bool OnSurface { get; init; }   // its template's on_surface: may lie on the road, if low (MeshDepth)
    }

    /// The meshes of the on_surface templates, marked.
    static void MarkOnSurface(JsonObject templates, Dictionary<string, Mesh> meshes)
    {
        foreach (var (name, tpl) in templates)
            if (OnSurface.Template(tpl) && meshes.TryGetValue(name, out var mesh)) meshes[name] = mesh with { OnSurface = true };
    }
}
