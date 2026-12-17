using System.Numerics;

namespace AcrRef;

/// fork extension (IR stages, ACRMapGenerator): box UVs kept true where the service park's pad moves the ground.
/// Visuals.BoxUv projects each triangle on the axis plane its normal points along most; ServicePark.FlattenGround then
/// moves vertices up or down to the pad (tens of metres on a hillside), so a triangle projected on the plan can become a
/// steep batter and its texture stretches (Perafort SS6: 7852 triangles, UV / true area down to 0.31). Here the triangles
/// with a moved vertex are projected again as BoxUv would project them now.
internal static partial class NativeGround
{
    /// The repeat (UE cm) a box-projected section was given (Visuals.BoxUv), kept on the section itself.
    public static void RememberBox(ProcMesh.Section s, float repeatCm) => s.BoxRepeatCm = repeatCm;

    /// The triangles with a moved vertex (moved: one flag per vertex, as the section had them) projected again on the axis
    /// plane their normal now points along most. A moved vertex takes its first such plane; a vertex already on the plane
    /// is shared; else the vertex is copied (with every per-vertex list the section fills). Returns what it did, for the
    /// build report, or null for a section BoxUv did not project.
    public static string? ReprojectBox(ProcMesh.Section s, bool[] moved)
    {
        if (s.BoxRepeatCm is not { } rep) return null;
        int n0 = s.Pos.Count;
        if (s.Uv.Count != n0 || moved.Length != n0) return null;
        var claimed = new sbyte[n0];   // a moved vertex's plane + 1, 0 = none yet
        var copies = new Dictionary<(uint v, int axis), uint>();
        bool tan = s.Tan.Count == n0, flip = s.TanFlip.Count == n0, col = s.Colors.Count == n0,
             uv1 = s.Uv1.Count == n0, uv2 = s.Uv2.Count == n0, uv3 = s.Uv3.Count == n0;
        int tris = 0;
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            uint a = s.Idx[t], b = s.Idx[t + 1], c = s.Idx[t + 2];
            if (!(moved[a] || moved[b] || moved[c])) continue;
            tris++;
            var n = Vector3.Abs(Vector3.Cross(s.Pos[(int)b] - s.Pos[(int)a], s.Pos[(int)c] - s.Pos[(int)a]));
            int axis = n.Z >= n.X && n.Z >= n.Y ? 2 : n.X >= n.Y ? 0 : 1;   // as BoxUv
            for (int k = 0; k < 3; k++)
            {
                uint v = s.Idx[t + k];
                var p = s.Pos[(int)v];
                var uv = axis switch { 2 => new Vector2(p.X, p.Y), 0 => new Vector2(p.Y, p.Z), _ => new Vector2(p.X, p.Z) } / rep;
                if (moved[v])
                {
                    if (claimed[v] == 0) { claimed[v] = (sbyte)(axis + 1); s.Uv[(int)v] = uv; continue; }
                    if (claimed[v] == axis + 1) continue;
                }
                else if (Vector2.DistanceSquared(s.Uv[(int)v], uv) < 1e-6f) continue;   // already on this plane
                if (!copies.TryGetValue((v, axis), out var nv))
                {
                    copies[(v, axis)] = nv = (uint)s.Pos.Count;
                    s.Pos.Add(p); s.Nrm.Add(s.Nrm[(int)v]); s.Uv.Add(uv);
                    if (tan) s.Tan.Add(s.Tan[(int)v]);
                    if (flip) s.TanFlip.Add(s.TanFlip[(int)v]);
                    if (col) s.Colors.Add(s.Colors[(int)v]);
                    if (uv1) s.Uv1.Add(s.Uv1[(int)v]);
                    if (uv2) s.Uv2.Add(s.Uv2[(int)v]);
                    if (uv3) s.Uv3.Add(s.Uv3[(int)v]);
                }
                s.Idx[t + k] = nv;
            }
        }
        return $"box UVs again on {tris} triangles ({copies.Count} vertices copied)";
    }
}
