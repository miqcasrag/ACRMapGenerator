using System.Numerics;
using System.Text.Json.Nodes;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): buildings drawn with façades. A template with `acr_facade` {texture, bay_m, floor_m,
/// ground, window, balcony, balcony_share} (ACRMapGenerator's building boxes of two storeys or more) is drawn as its
/// render mesh's box: each wall cut into columns about bay_m wide (as many as fit, stretched to fill it) and storeys
/// (as many as fit; floor_m high down from the roof, so the pieces of a building on a slope keep their floors level,
/// the ground floor what is left), each cell a rectangle of the atlas (UV u0, v0, u1, v1; v down the image): the ground floor one of `ground`,
/// the others one of `window`, or of `balcony` up a whole column (balcony_share of a wall's columns). Which, from the
/// instance id, the wall, the column and the storey (the same every build). The cells go into a section of their own,
/// "facade:" + texture (its UVs as made here, not box-projected), the roof into the concrete class section. Visuals
/// gives that section the texture (render/<texture> in the Stage IR folder) through a generated MIC.
internal static partial class VisualObjects
{
    public const string FacadePrefix = "facade:";

    sealed class Facades
    {
        sealed record Spec(string Section, float Bay, float Floor, Vector4[] Ground, Vector4[] Window, Vector4[] Balcony, double BalconyShare);

        readonly Dictionary<string, Spec> _specs = new();

        /// The templates with acr_facade; their sections are made here, before the instances are drawn.
        public Facades(JsonObject templates, Dictionary<string, ProcMesh.Section> sec)
        {
            foreach (var (tname, tpl) in templates)
            {
                if (tpl?["acr_facade"] is not JsonObject f) continue;
                static Vector4[] Cells(JsonNode? a, string what) =>
                    (a as JsonArray ?? throw new InvalidDataException($"acr_facade.{what}: missing")).Select(c =>
                    {
                        var v = c!.AsArray().Select(x => x!.GetValue<float>()).ToArray();
                        if (v.Length != 4) throw new InvalidDataException($"acr_facade.{what}: a cell is [u0, v0, u1, v1]");
                        return new Vector4(v[0], v[1], v[2], v[3]);
                    }).ToArray();
                var spec = new Spec(FacadePrefix + f["texture"]!.GetValue<string>(), f["bay_m"]!.GetValue<float>() * 100, f["floor_m"]!.GetValue<float>() * 100,
                                    Cells(f["ground"], "ground"), Cells(f["window"], "window"), Cells(f["balcony"], "balcony"),
                                    f["balcony_share"]?.GetValue<double>() ?? 0);
                if (spec.Bay <= 0 || spec.Floor <= 0 || spec.Ground.Length == 0 || spec.Window.Length == 0)
                    throw new InvalidDataException($"{tname}: acr_facade needs bay_m, floor_m > 0 and ground and window cells");
                _specs[tname] = spec;
                sec.TryAdd(spec.Section, new ProcMesh.Section());
            }
        }

        /// The instance drawn with façades (true), or not a façade template (false: drawn as before). mesh: its render
        /// mesh (a box: its bounds are used), m: template frame -> IR frame (y up), ue: IR -> UE.
        public bool Draw(string tname, string id, Mesh mesh, Matrix4x4 m, Dictionary<string, ProcMesh.Section> sec, Func<Vector3, V3> ue)
        {
            if (!_specs.TryGetValue(tname, out var f)) return false;
            var s = sec[f.Section];
            Vector3 lo = mesh.Min, hi = mesh.Max;
            Vector3 W(float x, float y, float z) => Vector3.Transform(new Vector3(x, y, z), m);
            Vector3 U(Vector3 w) { var u = ue(w); return new Vector3((float)u.X, (float)u.Y, (float)u.Z); }
            var mid = W((lo.X + hi.X) / 2, lo.Y, (lo.Z + hi.Z) / 2);
            // the walls' bottom edges in the template frame (x, z)
            (Vector2 a, Vector2 b)[] walls = [(new(hi.X, lo.Z), new(hi.X, hi.Z)), (new(lo.X, hi.Z), new(lo.X, lo.Z)),
                                               (new(lo.X, hi.Z), new(hi.X, hi.Z)), (new(hi.X, lo.Z), new(lo.X, lo.Z))];
            for (int k = 0; k < walls.Length; k++)
            {
                var (a, b) = walls[k];
                Vector3 p0 = W(a.X, lo.Y, a.Y), p1 = W(b.X, lo.Y, b.Y), q0 = W(a.X, hi.Y, a.Y), q1 = W(b.X, hi.Y, b.Y);
                var c = (p0 + p1) / 2 - mid;
                var n = Vector3.Normalize(new Vector3(c.X, 0, c.Z));
                if (Vector3.Dot(p1 - p0, Vector3.Cross(-n, Vector3.UnitY)) < 0) { (p0, p1) = (p1, p0); (q0, q1) = (q1, q0); }   // left to right, seen from outside
                // IR is in metres; the cell sizes are in cm (as the UE frame): compare in metres
                float width = Vector3.Distance(new Vector3(p0.X, 0, p0.Z), new Vector3(p1.X, 0, p1.Z)) * 100, height = (q0.Y - p0.Y) * 100;
                int bays = Math.Max(1, (int)MathF.Round(width / f.Bay)), floors = Math.Max(1, (int)MathF.Round(height / f.Floor));
                // storeys floor_m high down from the roof (level across the pieces of a building on a slope, which
                // share their roof), the ground floor what is left (half to one and a half storeys)
                float Level(int j) => j == 0 ? 0 : j >= floors ? height : height - (floors - j) * f.Floor;
                var nUe = U(p0 + n) - U(p0);
                for (int i = 0; i < bays; i++)
                {
                    bool balcony = f.Balcony.Length > 0 && Unit(Hash(id, k, i, -1)) < f.BalconyShare;
                    for (int j = 0; j < floors; j++)
                    {
                        var cells = j == 0 ? f.Ground : balcony ? f.Balcony : f.Window;
                        var r = cells[(int)(Hash(id, k, i, j) % (uint)cells.Length)];
                        Vector3 P(float t, float h) => Vector3.Lerp(Vector3.Lerp(p0, p1, t), Vector3.Lerp(q0, q1, t), h);
                        float t0 = (float)i / bays, t1 = (float)(i + 1) / bays, h0 = Level(j) / height, h1 = Level(j + 1) / height;
                        Quad(s, [U(P(t0, h0)), U(P(t1, h0)), U(P(t1, h1)), U(P(t0, h1))],
                             [new(r.X, r.W), new(r.Z, r.W), new(r.Z, r.Y), new(r.X, r.Y)], nUe);
                    }
                }
            }
            // the roof: the concrete class section (box-projected with the rest of it)
            var top = U(W(0, hi.Y + 1, 0)) - U(W(0, hi.Y, 0));
            Quad(sec["concrete"], [U(W(lo.X, hi.Y, lo.Z)), U(W(hi.X, hi.Y, lo.Z)), U(W(hi.X, hi.Y, hi.Z)), U(W(lo.X, hi.Y, hi.Z))],
                 [Vector2.Zero, Vector2.Zero, Vector2.Zero, Vector2.Zero], top);
            return true;
        }

        /// Four vertices (UE) of a flat quad facing `outward` (UE), as two triangles wound as AddMesh winds them.
        public static void Quad(ProcMesh.Section s, Vector3[] p, Vector2[] uv, Vector3 outward)   // public: VisualObjects.Strips.cs
        {
            uint b = (uint)s.Pos.Count;
            var nrm = Vector3.Normalize(outward);
            for (int i = 0; i < 4; i++) { s.Pos.Add(p[i]); s.Nrm.Add(nrm); s.Uv.Add(uv[i]); }
            bool flip = Vector3.Dot(Vector3.Cross(p[1] - p[0], p[2] - p[0]), nrm) > 0;
            s.Idx.AddRange(flip ? new[] { b, b + 2, b + 1, b, b + 3, b + 2 } : new[] { b, b + 1, b + 2, b, b + 2, b + 3 });
        }

        /// FNV-1a of the instance id and three numbers, then mixed: the same choice every build.
        static uint Hash(string id, int a, int b, int c)
        {
            uint h = 2166136261;
            foreach (char ch in id) h = (h ^ ch) * 16777619;
            foreach (int v in (ReadOnlySpan<int>)[a, b, c]) h = (h ^ (uint)v) * 16777619;
            h ^= h >> 16; h *= 0x7feb352d; h ^= h >> 15; h *= 0x846ca68b; h ^= h >> 16;
            return h;
        }

        static double Unit(uint h) => (h >> 8) / 16777216.0;
    }
}
