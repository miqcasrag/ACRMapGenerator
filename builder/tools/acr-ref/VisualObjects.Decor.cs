using System.Numerics;
using System.Text.Json.Nodes;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): decor for VisualObjects.Build. Instances of a template with `decor: true`, an acr_render
/// game mesh and no shapes (ACRMapGenerator's grass clumps, small shrubs) are drawn with that mesh after the solid
/// objects, never solid (no collider, not counted as solid), within [objects] max_decor_bytes and the room left in the
/// visuals export. [objects] decor = false: none.
internal static partial class VisualObjects
{
    /// One decor template's instances (seen in the physics bounds) and what became of them.
    sealed class Decor { public int Seen, Drawn, Road, Budget, Heavy, ByRef; public long Triangles, Bytes; public double RoadDepth; }

    sealed class DecorObjects
    {
        public readonly bool On;
        readonly long maxBytes;
        readonly SortedDictionary<string, Decor> templates = new();
        readonly JsonArray withShapes = new();
        List<(string tname, Mesh mesh, Matrix4x4 m, V3 at, string id)> draw = new();
        long budget;

        public DecorObjects(Toml cfg)
        {
            On = !cfg["objects"].TryGetValue("decor", out var v) || v is true || v is double d && d != 0;
            maxBytes = cfg["objects"].ContainsKey("max_decor_bytes") ? (long)cfg.Num("objects", "max_decor_bytes") : 400_000_000;
        }

        /// A template with `decor: true` and no shapes is decor; with shapes the flag is ignored (the template is drawn as
        /// any other). True: decor while decor is off, so its game mesh is not read.
        public bool SkipTemplate(string tname, JsonNode? tpl)
        {
            if (tpl?["decor"] is not JsonValue v || !v.TryGetValue<bool>(out var on) || !on) return false;
            if (tpl["bodies"]?.AsArray().Any(b => b?["shapes"]?.AsArray().Count > 0) == true) { withShapes.Add(tname); return false; }
            templates[tname] = new Decor();
            return !On;
        }

        /// An instance in the physics bounds. True if it is decor: collected to be drawn after the loop (Draw), or counted
        /// as not drawn: decor off, no game mesh (not --visuals-textured, or nothing left to draw), over
        /// max_game_mesh_triangles, or reaching into the road corridor as a render mesh may not (never drawn as a proxy).
        public bool Collect(string tname, Mesh? mesh, Matrix4x4 m, V3 at, string id, int maxGameTris, Func<Mesh, double> depth, double penLimit)
        {
            if (!templates.TryGetValue(tname, out var dc)) return false;
            dc.Seen++;
            if (!On || mesh is not { Game: true }) return true;
            if (mesh.Idx.Length / 3 > maxGameTris) { dc.Heavy++; return true; }
            if (depth(mesh) is var dd && dd > penLimit) { dc.Road++; dc.RoadDepth = Math.Max(dc.RoadDepth, dd); return true; }
            draw.Add((tname, mesh, m, at, id));
            return true;
        }

        /// Draws the collected decor within max_decor_bytes and the room the visuals export has left after the objects
        /// already in sec (room: the cell's 2 GiB less the ground, road and vista, Visuals); over it, the instances farthest
        /// from the road edges are dropped (clearance to the gate edges at the instance origin, then IR order). An
        /// instance's bytes are counted before it is drawn (DrawBytes); drawn by template, so each one's export bytes are
        /// reported (ProcMesh.VertexBytes, + 4 per index); the sections' other content is already in.
        public void Draw(Dictionary<string, ProcMesh.Section> sec, Dictionary<string, int> counts, long room, RoadCorridor road,
                         ByReference byRef, Func<Vector3, V3> ue)
        {
            var drawBytes = new Dictionary<Mesh, long>();
            long DrawBytes(Mesh mesh)
            {
                if (drawBytes.TryGetValue(mesh, out var b)) return b;
                var used = new HashSet<(string, uint)>();   // AddMeshSplit: each section its own copy of the vertices it uses
                Vector2 Extra(int k, uint i) => mesh.Own?.UvExtra[k][i] ?? Vector2.Zero;
                for (int t = 0; t + 2 < mesh.Idx.Length; t += 3)
                {
                    var (p0, p1, p2) = (mesh.Pos[mesh.Idx[t]], mesh.Pos[mesh.Idx[t + 1]], mesh.Pos[mesh.Idx[t + 2]]);
                    if (Vector3.Cross(p1 - p0, p2 - p0).LengthSquared() == 0) continue;   // not drawn (AddMeshSplit)
                    b += 12;
                    for (int k = 0; k < 3; k++)
                        if (mesh.Idx[t + k] is var i && used.Add((mesh.TriMaterial[t / 3], i)))
                            b += ProcMesh.VertexSize(mesh.Uv[i], Extra(0, i), Extra(1, i), Extra(2, i));
                }
                return drawBytes[mesh] = b;
            }
            long objBytes = sec.Values.Where(s => s.Idx.Count > 0).Sum(ProcMesh.SectionBytes);
            budget = Math.Max(0, Math.Min(maxBytes, room - objBytes));
            // by reference: an instance placed by reference costs the export nothing, so it is decided first (IR order)
            // and only the copied instances share the budget; one placed by reference is never dropped
            var refd = draw.Select(x => byRef.Place(x.mesh, x.m, x.tname, x.id)).ToList();
            long Cost(int i) => refd[i] ? 0 : DrawBytes(draw[i].mesh);
            long wanted = Enumerable.Range(0, draw.Count).Sum(Cost);
            if (wanted > budget)
            {
                double Clear(V3 q) => road.QueryNear(q.X, q.Y).clearance is var c && c < double.MaxValue ? c : road.Query(q.X, q.Y).clearance;
                long sum = 0; bool full = false;
                var keep = new HashSet<int>();
                foreach (var (x, i) in draw.Select((x, i) => (x, i)).OrderBy(t => Clear(t.x.at)).ThenBy(t => t.i))
                {
                    if (refd[i]) { keep.Add(i); continue; }
                    long bytes = Cost(i);
                    if (full || sum + bytes > budget) { full = true; templates[x.tname].Budget++; continue; }
                    sum += bytes; keep.Add(i);
                }
                refd = refd.Where((_, i) => keep.Contains(i)).ToList();
                draw = draw.Where((_, i) => keep.Contains(i)).ToList();
            }
            var keys = new Dictionary<Mesh, string[]>();
            foreach (var g in draw.Select((x, i) => (x, byRefd: refd[i])).GroupBy(t => t.x.tname))
            {
                var start = sec.ToDictionary(kv => kv.Key, kv => (v: kv.Value.Pos.Count, i: kv.Value.Idx.Count));
                var dc = templates[g.Key];
                foreach (var ((_, mesh, m, _, _), byRefd) in g)
                {
                    dc.Drawn++; dc.Triangles += mesh.Idx.Length / 3;
                    if (byRefd) { dc.ByRef++; continue; }   // placed by reference above
                    AddMeshSplit(t => sec[mesh.TriMaterial[t]], _ => false, mesh, m, ue);
                    if (!keys.TryGetValue(mesh, out var ks)) keys[mesh] = ks = mesh.TriMaterial.Distinct().ToArray();
                    foreach (var key in ks) counts[key] = counts.GetValueOrDefault(key) + 1;
                }
                dc.Bytes = sec.Sum(kv => ProcMesh.VertexBytes(kv.Value, start[kv.Key].v, kv.Value.Pos.Count) + 4L * (kv.Value.Idx.Count - start[kv.Key].i));
            }
        }

        /// The decor part of the report (in game_mesh_sections too, not in the solid counts); none without decor
        /// templates. gameMeshes: Build was given game meshes (--visuals-textured 1, IR stages).
        public void Report(JsonObject r, Dictionary<string, Mesh> meshes, bool gameMeshes)
        {
            if (templates.Count == 0 && withShapes.Count == 0) return;
            long bytes = templates.Values.Sum(d => d.Bytes);
            r["decor"] = On ? $"drawn, at most {budget} export bytes" + (budget < maxBytes ? " (the room left in the visuals export)" : "")
                            : "off ([objects] decor = false): not drawn";
            r["decor_budget_bytes"] = budget;
            r["decor_instances"] = templates.Values.Sum(d => d.Drawn);
            r["decor_triangles"] = templates.Values.Sum(d => d.Triangles);
            r["decor_dropped_budget"] = templates.Values.Sum(d => d.Budget);
            r["decor_dropped_road"] = templates.Values.Sum(d => d.Road);
            r["decor_dropped_too_heavy"] = templates.Values.Sum(d => d.Heavy);
            r["decor_not_drawn_off"] = On ? 0 : templates.Values.Sum(d => d.Seen);
            r["decor_without_game_mesh"] = On ? templates.Where(kv => !meshes.TryGetValue(kv.Key, out var dm) || !dm.Game).Sum(kv => kv.Value.Seen) : 0;
            r["decor_export_bytes"] = bytes;
            r["decor_ignored_with_shapes"] = withShapes;
            r["decor_templates"] = new JsonObject(templates.Select(kv =>
            {
                var (t, d) = (kv.Key, kv.Value);
                var gm = meshes.GetValueOrDefault(t);
                string what = !On ? $"{d.Seen} instances, not drawn (decor off)"
                    : gm is not { Game: true } ? $"{d.Seen} instances, not drawn: no game mesh ({(!gameMeshes ? "acr_render needs --visuals-textured 1, IR stages" : "nothing to draw, see game_meshes")})"
                    : $"{gm.Idx.Length / 3} triangles each: {d.Seen} instances, {d.Drawn} drawn{(d.ByRef > 0 ? $" ({d.ByRef} by reference)" : "")} ({d.Triangles} triangles, {d.Bytes} export bytes"
                      + (d.Drawn > 0 ? $", {d.Bytes / d.Drawn} per instance" : "") + $"), {d.Road} dropped on the road"
                      + (d.Road > 0 ? $" (up to {d.RoadDepth / 100:0.00} m into the corridor)" : "") + $", {d.Budget} over the decor budget"
                      + (d.Heavy > 0 ? $", {d.Heavy} over max_game_mesh_triangles" : "");
                return KeyValuePair.Create(t, (JsonNode?)what);
            }));
        }
    }
}
