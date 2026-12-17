using System.Numerics;

namespace AcrRef;

/// fork extension, IRs from other producers (Ir.FromProducer) with [textured] road_planar_over_stretch in
/// config/visuals.toml: a road triangle whose centreline-following UV0 is stretched past that factor of the nominal
/// scale (across road_uv0_across_m, along road_uv0_along_m) gets its own vertices with world-planar UVs at the same
/// scale, as RoadUv gives the side roads beyond road_follow_max_m. Those are the mouths of the side roads within
/// road_follow_max_m (ACRMapGenerator's junctions: their tarmac carries the route's code) and the inside of tight
/// bends, where "along" folds. Without the key, or for DR2 stages, nothing changes. Only UVs: positions and normals are
/// copied as they are.
internal static class RoadUvStretch
{
    public static int Planar(StageBuild.Ir ir, Toml cfg, ProcMesh.Section road, double a0, double l0, double l1, double tl)
    {
        if (!ir.FromProducer || !cfg["textured"].TryGetValue("road_planar_over_stretch", out var o)) return 0;
        double k = Convert.ToDouble(o), nomU = a0 / 100, nomV = l0 / 100;
        bool tan = road.Tan.Count == road.Pos.Count;
        int n = 0;
        for (int t = 0; t + 2 < road.Idx.Count; t += 3)
        {
            int a = (int)road.Idx[t], b = (int)road.Idx[t + 1], c = (int)road.Idx[t + 2];
            if (!Stretched(road, a, b, c, nomU, nomV, k)) continue;
            n++;
            for (int j = 0; j < 3; j++)
            {
                int v = (int)road.Idx[t + j];
                var q = road.Pos[v];
                road.Idx[t + j] = (uint)road.Pos.Count;
                road.Pos.Add(q); road.Nrm.Add(road.Nrm[v]); if (tan) road.Tan.Add(road.Tan[v]);
                road.Uv.Add(new Vector2((float)(q.X / a0), (float)(q.Y / l0)));
                road.Uv1.Add(new Vector2(road.Uv3IsDistance ? road.Uv1[v].X : 0.5f, (float)(q.Y / l1)));
                road.Uv2.Add(new Vector2(0.5f, (float)(q.Y / tl)));
                road.Uv3.Add(road.Uv3IsDistance ? road.Uv3[v] : new Vector2(0.5f, (float)(q.Y / tl)));
            }
        }
        Console.WriteLine($"visuals: road UVs: {n} triangles stretched past {k}x along the centreline (junction mouths, tight bends) world-planar");
        return n;
    }

    /// UV0 scale (world metres per UV unit along U and V, as RoadUv.Stretch measures it) outside [nominal / k, nominal x k],
    /// or UVs collapsed to a line.
    static bool Stretched(ProcMesh.Section s, int a, int b, int c, double nomU, double nomV, double k)
    {
        double du1 = s.Uv[b].X - s.Uv[a].X, dv1 = s.Uv[b].Y - s.Uv[a].Y, du2 = s.Uv[c].X - s.Uv[a].X, dv2 = s.Uv[c].Y - s.Uv[a].Y;
        double det = du1 * dv2 - du2 * dv1;
        if (Math.Abs(det) < 1e-12) return true;
        var e1 = s.Pos[b] - s.Pos[a]; var e2 = s.Pos[c] - s.Pos[a];
        double u = ((e1 * (float)dv2 - e2 * (float)dv1) / (float)det).Length() / 100;
        double v = ((e2 * (float)du1 - e1 * (float)du2) / (float)det).Length() / 100;
        return u < nomU / k || u > nomU * k || v < nomV / k || v > nomV * k;
    }
}
