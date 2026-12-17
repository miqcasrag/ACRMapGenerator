using System.Numerics;
using System.Text.Json.Nodes;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): strips along a line. A template with `acr_strip` {texture, height_m, repeat_m, line}
/// (ACRMapGenerator's red and white tape) is drawn as an upright band hanging height_m down from `line` ([[x, y, z], ...],
/// its upper edge, metres, the template's frame), seen from both sides, its texture repeated every repeat_m along it
/// (v 0 at the upper edge). Never solid, and not kept out of the road corridor: a tape across a road is there to close
/// it. The bands go into a section of their own, "strip:" + texture, which Visuals gives the IR's texture through a
/// generated MIC (Visuals.Strips.cs). One with `acr_tape` too is the game's own tape where it can be
/// (GameMeshInstances.Tape.cs): its poles are among the decor, so it waits until that is placed (DrawWaiting).
internal static partial class VisualObjects
{
    public const string StripPrefix = "strip:";

    sealed class Strips
    {
        sealed record Spec(string Section, float Height, float Repeat, Vector3[] Line, JsonNode? Tape);

        readonly Dictionary<string, Spec> _specs = new();
        readonly List<(string tname, Matrix4x4 m)> _waiting = new();
        readonly GameMeshInstances? _byRef;
        int _drawn, _tapes;
        double _metres;

        public Strips(JsonObject templates, Dictionary<string, ProcMesh.Section> sec, GameMeshInstances? byRef)
        {
            _byRef = byRef;
            foreach (var (tname, tpl) in templates)
            {
                if (tpl?["acr_strip"] is not JsonObject s) continue;
                var line = s["line"]!.AsArray().Select(p => new Vector3(p![0]!.GetValue<float>(), p[1]!.GetValue<float>(), p[2]!.GetValue<float>())).ToArray();
                var spec = new Spec(StripPrefix + s["texture"]!.GetValue<string>(), s["height_m"]!.GetValue<float>(), s["repeat_m"]!.GetValue<float>(), line, tpl["acr_tape"]);
                if (line.Length < 2 || spec.Height <= 0 || spec.Repeat <= 0)
                    throw new InvalidDataException($"{tname}: acr_strip needs a line of two points or more, height_m and repeat_m > 0");
                _specs[tname] = spec;
                sec.TryAdd(spec.Section, new ProcMesh.Section());
            }
        }

        public bool Has(string tname) => _specs.ContainsKey(tname);

        /// The instance drawn as a strip (true), or not a strip template (false: drawn as before).
        public bool Draw(string tname, Matrix4x4 m, Dictionary<string, ProcMesh.Section> sec, Func<Vector3, V3> ue)
        {
            if (!_specs.TryGetValue(tname, out var f)) return false;
            if (_byRef is not null && f.Tape is not null) _waiting.Add((tname, m));
            else Band(f, m, sec, ue);
            return true;
        }

        /// After the poles are placed: the game's tape between them, or else the strip.
        public void DrawWaiting(Dictionary<string, ProcMesh.Section> sec, Func<Vector3, V3> ue)
        {
            foreach (var (tname, m) in _waiting)
                if (_byRef!.TakeTape(tname, _specs[tname].Tape!, p => ue(Vector3.Transform(p, m)))) _tapes++;
                else Band(_specs[tname], m, sec, ue);
        }

        void Band(Spec f, Matrix4x4 m, Dictionary<string, ProcMesh.Section> sec, Func<Vector3, V3> ue)
        {
            var s = sec[f.Section];
            Vector3 U(Vector3 p) { var u = ue(Vector3.Transform(p, m)); return new Vector3((float)u.X, (float)u.Y, (float)u.Z); }
            var down = new Vector3(0, -f.Height, 0);
            float at = 0;
            for (int i = 0; i + 1 < f.Line.Length; i++)
            {
                Vector3 a = f.Line[i], b = f.Line[i + 1];
                float len = Vector3.Distance(a, b);
                if (len < 1e-4f) continue;
                float u0 = at / f.Repeat, u1 = (at + len) / f.Repeat;
                at += len;
                Vector3[] p = [U(a), U(b), U(b + down), U(a + down)];
                Vector2[] uv = [new(u0, 0), new(u1, 0), new(u1, 1), new(u0, 1)];
                var n = Vector3.Cross(p[1] - p[0], p[3] - p[0]);
                if (n.LengthSquared() == 0) continue;
                Facades.Quad(s, p, uv, n);
                Facades.Quad(s, p, uv, -n);
            }
            _drawn++; _metres += at;
        }

        /// Only with strip templates, so a report without any is unchanged.
        public void Report(JsonObject r)
        {
            if (_specs.Count > 0) r["strips"] = $"{_drawn} drawn, {_metres:0} m" + (_tapes > 0 ? $"; {_tapes} as the game's tape" : "");
        }
    }
}
