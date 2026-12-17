using System.Numerics;
using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Assets.Exports.StaticMesh;

namespace AcrRef;

/// (fork extension) One LOD (LOD0 unless asked) of one of the game's own static meshes, for an IR object template that
/// names it in `acr_render.mesh` (e.g. ACRMapGenerator's procedural guardrails: SM_MetalGuardrailASimpleCenter, drawn
/// with its own MI_MetalGuardrailA and UVs instead of a texture box-projected over a home-made mesh; its trees: the game's
/// foliage meshes, each section with its own material). Read from the player's game at build time, never shipped in the IR.
///
/// Frame: the IR template frame (metres, x along, y up, z across, right-handed, glTF counter-clockwise front faces) from
/// UE's (cm, X, Y, Z up, left-handed): x = X, y = Z, z = Y. That swap mirrors, which turns UE's clockwise front faces
/// into counter-clockwise ones, so the triangle order is kept. Normals and tangents get the same swap (a reflection is
/// its own inverse transpose).
internal static class GameMesh
{
    /// Pos / Uv (UV0) / Idx as before; the rest (fork extension, trees) describe the LOD read and its sections:
    /// Sections cover Idx in order (FirstIndex, NumTriangles) with the section's own material (StaticMaterials[MaterialIndex])
    /// and that material's class (MaterialInstanceConstant or Material); Nrm / Tan per vertex in the same frame, TanSign the
    /// binormal sign (TangentZ.W), Uv1..Uv3 the next UV channels (zero where the mesh has fewer), Colour per vertex as
    /// FColor BGRA bytes (null: the mesh has no colour buffer).
    public sealed record Data(string Name, Vector3[] Pos, Vector2[] Uv, uint[] Idx)
    {
        public int Lod { get; init; }
        public int LodCount { get; init; } = 1;
        public int UvChannels { get; init; } = 1;
        public Section[] Sections { get; init; } = [];
        public Vector3[] Nrm { get; init; } = [];
        public Vector3[] Tan { get; init; } = [];
        public float[] TanSign { get; init; } = [];
        public Vector2[][] UvExtra { get; init; } = [];   // UV1, UV2, UV3
        public uint[]? Colour { get; init; }
    }

    public sealed record Section(int FirstIndex, int NumTriangles, int MaterialIndex, string? Material, string MaterialClass);

    /// "/Game/Props/X/SM_Y" (or "/Game/Props/X/SM_Y.SM_Y") -> acr/Content/Props/X/SM_Y.uasset
    public static string PackagePath(string gamePath)
    {
        var p = gamePath.Split('.')[0];
        if (!p.StartsWith("/Game/")) throw new ArgumentException($"acr_render.mesh must be a /Game/ path: {gamePath}");
        return "acr/Content/" + p["/Game/".Length..] + ".uasset";
    }

    public static Data Load(IFileProvider p, string gamePath) => Load(p, gamePath, 0);

    /// LOD `lod` of the mesh; past its last LOD the last one, and a LOD whose data is stripped from the cooked package
    /// gives the nearest coarser one that has data (else the nearest finer one).
    public static Data Load(IFileProvider p, string gamePath, int lod)
    {
        var mesh = p.LoadPackage(PackagePath(gamePath)).GetExports().OfType<UStaticMesh>().FirstOrDefault()
                   ?? throw new InvalidDataException($"no StaticMesh in {gamePath}");
        var lods = mesh.RenderData?.LODs ?? throw new InvalidDataException($"{gamePath}: no render data");
        static bool Has(FStaticMeshLODResources l) => !l.SkipLod && l.PositionVertexBuffer is { Verts.Length: > 0 } && l.VertexBuffer is not null && l.IndexBuffer is not null;
        int want = Math.Clamp(lod, 0, lods.Length - 1);
        int li = Enumerable.Range(want, lods.Length - want).Concat(Enumerable.Range(0, want).Reverse()).FirstOrDefault(i => Has(lods[i]), -1);
        if (li < 0) throw new InvalidDataException($"{gamePath}: no LOD with vertex data");
        var l = lods[li];
        var verts = l.PositionVertexBuffer!.Verts;
        var vb = l.VertexBuffer!;
        var ib = l.IndexBuffer!;
        int nuv = vb.NumTexCoords;
        var pos = verts.Select(v => new Vector3(v.X / 100, v.Z / 100, v.Y / 100)).ToArray();
        var uv = Enumerable.Range(0, verts.Length).Select(i => new Vector2(vb.UV[i].UV[0].U, vb.UV[i].UV[0].V)).ToArray();
        var idx = new uint[ib.Length];
        for (int i = 0; i < idx.Length; i++) idx[i] = (uint)ib[i];

        static Vector3 Swap(float x, float y, float z) => new(x, z, y);
        var nrm = new Vector3[verts.Length]; var tan = new Vector3[verts.Length]; var sign = new float[verts.Length];
        for (int i = 0; i < verts.Length; i++)
        {
            var tx = vb.UV[i].Normal[0]; var tz = vb.UV[i].Normal[2];
            nrm[i] = Swap(tz.X, tz.Y, tz.Z); tan[i] = Swap(tx.X, tx.Y, tx.Z); sign[i] = tz.W < 0 ? -1 : 1;
        }
        var extra = Enumerable.Range(1, 3).Select(c => Enumerable.Range(0, verts.Length)
            .Select(i => c < nuv ? new Vector2(vb.UV[i].UV[c].U, vb.UV[i].UV[c].V) : Vector2.Zero).ToArray()).ToArray();
        var cols = l.ColorVertexBuffer?.Data is { } cd && cd.Length == verts.Length
            ? cd.Select(c => (uint)c.B | (uint)c.G << 8 | (uint)c.R << 16 | (uint)c.A << 24).ToArray() : null;

        var sections = (l.Sections ?? []).Select(s =>
        {
            var mi = s.MaterialIndex >= 0 && s.MaterialIndex < (mesh.StaticMaterials?.Length ?? 0) ? mesh.StaticMaterials![s.MaterialIndex].MaterialInterface?.ResolvedObject : null;
            var path = mi?.GetPathName();
            return new Section(s.FirstIndex, s.NumTriangles, s.MaterialIndex, path is null ? null : path.Split('.')[0], mi?.Class?.Name.Text ?? "MaterialInstanceConstant");
        }).ToArray();
        return new Data(mesh.Name, pos, uv, idx)
        {
            Lod = li, LodCount = lods.Length, UvChannels = nuv, Sections = sections, Nrm = nrm, Tan = tan, TanSign = sign, UvExtra = extra, Colour = cols,
        };
    }

    /// (fork extension) Triangles per LOD ("-" where the cooked package strips that LOD's data).
    public static string LodSummary(UStaticMesh mesh) => string.Join(", ", (mesh.RenderData?.LODs ?? []).Select((l, i) =>
        $"LOD{i} " + (l.SkipLod || l.IndexBuffer is null ? "-" : $"{l.IndexBuffer.Length / 3} triangles / {l.Sections?.Length ?? 0} sections")));

    /// Wavefront OBJ of the converted mesh (positions, UV0, faces), to look at it.
    public static void WriteObj(Data d, string path)
    {
        using var w = new StreamWriter(path);
        w.WriteLine($"# {d.Name} LOD{d.Lod}: IR template frame (x along, y up, z across), metres");
        foreach (var v in d.Pos) w.WriteLine(FormattableString.Invariant($"v {v.X:0.####} {v.Y:0.####} {v.Z:0.####}"));
        foreach (var t in d.Uv) w.WriteLine(FormattableString.Invariant($"vt {t.X:0.#####} {1 - t.Y:0.#####}"));
        for (int i = 0; i + 2 < d.Idx.Length; i += 3)
            w.WriteLine($"f {d.Idx[i] + 1}/{d.Idx[i] + 1} {d.Idx[i + 1] + 1}/{d.Idx[i + 1] + 1} {d.Idx[i + 2] + 1}/{d.Idx[i + 2] + 1}");
    }
}
