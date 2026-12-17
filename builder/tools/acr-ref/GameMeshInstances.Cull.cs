namespace AcrRef;

/// fork extension (IR stages): the ground cover placed by reference (the grass clumps: decor the car drives
/// through) fades out with distance, as the game's own small cover does. Its HierarchicalInstancedStaticMeshComponents
/// get InstanceStartCullDistance / InstanceEndCullDistance (cm): from the start the instances fade out, past the end they
/// are not drawn. The game's grass meshes have one LOD (SM_WildGrass01, SM_Drygrass04: LOD0 only), so without it every
/// clump in view is drawn at full detail however far. Hafren's own (WalesS4HafrenSouth, its 163 cells): small rocks
/// 7500 / 10000, dead leaves 8000 / 10000, its trees and logs none.
///
/// [objects] cover_cull_m = [start, end] (m), for the meshes whose package path starts with one of
/// [objects] cover_cull_paths; cover_cull_m = [] or absent: none (the components as before, byte for byte).
/// pebble_cull_m, pebble_cull_paths: the same for the loose stones on and beside the road, at their own distances.
///
/// Not the flags the game's own grass components carry (CustomGrassRegistererComponent, GreeceS4Loutraki: no dynamic
/// shadow, no distance field lighting, not in reflection, sky or scene captures, density and cull distance scaling): set
/// on these components, the grass went from the stage in the game (Perafort SS1, December 2026: only the bushes, under
/// another path, were left), with density scaling or without.
internal sealed partial class GameMeshInstances
{
    /// The (start, end) cull distances in cm of a mesh's component, or null (none: drawn as far as the game draws it).
    public Func<string, (int start, int end)?> Cull { get; set; } = _ => null;

    public static Func<string, (int start, int end)?> CoverCull(Toml cfg)
    {
        var pebbles = CullOf(cfg, "pebble_cull");   // the first that names the mesh
        var cover = CullOf(cfg, "cover_cull");
        return mesh => pebbles(mesh) ?? cover(mesh);
    }

    /// [objects] <key>_m and <key>_paths.
    static Func<string, (int start, int end)?> CullOf(Toml cfg, string key)
    {
        var o = cfg["objects"];
        if (!o.TryGetValue(key + "_m", out var v) || v is not object[] { Length: 2 } a || a[0] is not double s || a[1] is not double e)
            return _ => null;
        if (!(s >= 0 && e > s)) throw new InvalidDataException($"[objects] {key}_m = [{s}, {e}]: the start must be under the end");
        var prefixes = o.TryGetValue(key + "_paths", out var p) && p is object[] pa ? pa.OfType<string>().ToArray() : [];
        (int, int) cm = ((int)Math.Round(s * 100), (int)Math.Round(e * 100));
        return mesh => prefixes.Any(x => mesh.StartsWith(x, StringComparison.OrdinalIgnoreCase)) ? cm : null;
    }

    /// The check's side: a component's cull distances read back against the config's for its mesh.
    static string? CullProblem(Parsed r, string mesh, Func<string, (int start, int end)?> want)
    {
        var w = want(mesh);
        var got = r.CullStart != 0 || r.CullEnd != 0 ? (r.CullStart, r.CullEnd) : ((int, int)?)null;
        return got == w ? null : $"cull distances {(got is { } g ? $"{g.Item1}-{g.Item2} cm" : "none")}, config {(w is { } x ? $"{x.start}-{x.end} cm" : "none")}";
    }
}
