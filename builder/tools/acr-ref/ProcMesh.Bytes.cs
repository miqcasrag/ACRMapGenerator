using System.Numerics;

namespace AcrRef;

/// fork extension: the bytes a section takes in the export, counted before it is written (decor objects within their
/// byte budget; Visuals: the gameplay cell's exports together under 2 GiB), and the self-test that holds the count to
/// what WriteSection writes.
internal static partial class ProcMesh
{
    /// Bytes vertices [from, to) of a section take in the export, as WriteSection writes them (VertexSize; StageSelfTest
    /// checks it against WriteVertex)
    public static long VertexBytes(Section s, int from, int to)
    {
        Vector2 Extra(List<Vector2> l, int i) => l.Count == s.Pos.Count ? l[i] : Vector2.Zero;
        long n = 0;
        for (int i = from; i < to; i++) n += VertexSize(s.Uv[i], Extra(s.Uv1, i), Extra(s.Uv2, i), Extra(s.Uv3, i));
        return n;
    }

    /// Bytes one vertex takes, as WriteVertex writes it: its first property header (2 bytes, and a byte of zero flags when
    /// a UV is zero), position and normal (6 doubles), the tangent's header with its flip flag or zero flags (3 bytes
    /// either way), the tangent (3 doubles), the colour (4) and each UV that is not zero (2 doubles).
    public static long VertexSize(Vector2 uv0, Vector2 uv1, Vector2 uv2, Vector2 uv3)
    {
        int k = (uv0 != Vector2.Zero ? 1 : 0) + (uv1 != Vector2.Zero ? 1 : 0) + (uv2 != Vector2.Zero ? 1 : 0) + (uv3 != Vector2.Zero ? 1 : 0);
        return 2 + (k < 4 ? 1 : 0) + 48 + 3 + 24 + 4 + 16 * k;
    }

    /// Bytes a section takes in the export, as WriteSection writes it (its header, the vertices, the indices, the bounds
    /// and flags), so the export's size is known before it is written (Visuals: the cell's 2 GiB)
    public static long SectionBytes(Section s)
    {
        bool anyZero = s.Pos.Count == 0 || s.Idx.Count == 0 || !s.Collision;
        return 2 + (anyZero ? 1 : 0) + (s.Pos.Count > 0 ? 4 + VertexBytes(s, 0, s.Pos.Count) : 0) + (s.Idx.Count > 0 ? 4 + 4L * s.Idx.Count : 0)
               + 48 + 1 + (s.Collision ? 1 : 0) + 1;
    }

    /// stage-selftest: SectionBytes against the bytes WriteSection writes, for a section with every kind
    /// of vertex (zero and non-zero UVs, flipped tangents, colours, with and without collision); "" when they agree
    public static string CheckSectionBytes()
    {
        var rnd = new Random(7);
        foreach (bool collision in new[] { false, true })
        {
            var s = new Section { Collision = collision };
            for (int i = 0; i < 64; i++)
            {
                Vector2 R(int bit) => (i >> bit & 1) == 1 ? new Vector2((float)rnd.NextDouble(), (float)rnd.NextDouble()) : Vector2.Zero;
                s.Pos.Add(new Vector3(i, 2 * i, 3)); s.Nrm.Add(Vector3.UnitZ); s.Uv.Add(R(0));
                s.Uv1.Add(R(1)); s.Uv2.Add(R(2)); s.Uv3.Add(R(3));
                s.Tan.Add(i % 3 == 0 ? Vector3.Zero : Vector3.UnitX); s.TanFlip.Add(i % 5 == 0); s.Colors.Add((uint)i);
            }
            for (uint i = 0; i + 2 < 64; i++) s.Idx.AddRange([i, i + 1, i + 2]);
            foreach (var x in new[] { s, new Section { Collision = collision } })
            {
                using var ms = new MemoryStream(); using var w = new BinaryWriter(ms);
                WriteSection(w, x); w.Flush();
                if (ms.Length != SectionBytes(x)) return $"{x.Pos.Count} vertices, collision {collision}: written {ms.Length}, counted {SectionBytes(x)}";
            }
        }
        return "";
    }
}
