using System.Numerics;

namespace AcrRef;

/// fork extension, IR stages with a ground bake (the MIC writer): collision ground of some surface codes drawn with a
/// tiling game texture of its own instead of the top-down ground bake. A code is given a lining in config/visuals.toml
/// [textured] as ground_look_<code> = "<lining>", and the lining's texture as ground_<lining>_texture (a game texture,
/// box-projected every ground_<lining>_tile_m like the steep texture). E.g. ACRMapGenerator's lined ditches: their verge
/// triangles carry DitchConcrete / DitchGravel (physics as the verge's), drawn in concrete or gravel. Each lining is a
/// section of its own, "terrain:lining_<lining>". Without such keys, or without a ground bake, those triangles stay in
/// the terrain section as before. Only how it is drawn: the car drives on each triangle's own surface code.
internal static class GroundLooks
{
    public const string SectionPrefix = "terrain:lining_";

    internal sealed record Lining(string Name, ProcMesh.Section Section, string Texture, double TileM);

    /// code -> its lining's section to collect the triangles in (empty unless textured IR visuals with a ground bake).
    public static Dictionary<string, Lining> For(Toml cfg, Visuals.Options opt)
    {
        var d = new Dictionary<string, Lining>();
        if (!opt.Textured || opt.Dr2 || opt.GroundBake is null && opt.NativeGround is null) return d;   // or the native ground (NativeGround)
        var t = cfg["textured"];
        var byName = new Dictionary<string, Lining>();
        foreach (var (key, v) in t)
        {
            if (!key.StartsWith("ground_look_") || v is not string name) continue;
            if (!byName.TryGetValue(name, out var lining))
                byName[name] = lining = new Lining(name, new ProcMesh.Section(), cfg.Str("textured", $"ground_{name}_texture"),
                                                   cfg.Num("textured", $"ground_{name}_tile_m"));
            d[key["ground_look_".Length..]] = lining;
        }
        return d;
    }

    /// The section a collision primitive of surface code `code` goes to: its lining's when it has one (first, also for a
    /// code the road has: e.g. a lined ditch beside it), else the road for a road code or a road paint code ([road]
    /// paint_codes in config/visuals.toml: ACRMapGenerator's painted lines, RoadLine, drawn as the road where they have
    /// no lining of their own), else the terrain.
    public static ProcMesh.Section Target(string code, Dictionary<string, Lining> linings, ICollection<string> roadCodes, Toml cfg,
                                          ProcMesh.Section road, ProcMesh.Section terrain)
    {
        if (linings.TryGetValue(code, out var lining)) return lining.Section;
        if (roadCodes.Contains(code)) return road;
        return cfg["road"].TryGetValue("paint_codes", out var pc) && pc is object[] paint && paint.OfType<string>().Contains(code)
            ? road : terrain;
    }

    /// The linings that got triangles, their normals normalised (as the terrain's).
    public static List<Lining> Used(Dictionary<string, Lining> looks)
    {
        var used = looks.Values.Distinct().Where(l => l.Section.Idx.Count > 0).OrderBy(l => l.Name).ToList();
        foreach (var s in used.Select(l => l.Section))
            for (int i = 0; i < s.Nrm.Count; i++) s.Nrm[i] = s.Nrm[i] == Vector3.Zero ? Vector3.UnitZ : Vector3.Normalize(s.Nrm[i]);
        return used;
    }
}
