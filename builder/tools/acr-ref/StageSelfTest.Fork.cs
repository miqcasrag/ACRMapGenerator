namespace AcrRef;

/// fork extension: stage-selftest's checks of the fork's own code, called from Run.
internal static partial class StageSelfTest
{
    /// The export's size counted before it is written (Visuals: the cell's 2 GiB; decor budget in bytes).
    static void SectionBytesTest(Action<bool, string> check)
    {
        var sectionBytes = ProcMesh.CheckSectionBytes();
        check(sectionBytes.Length == 0, "ProcMesh.SectionBytes = the bytes WriteSection writes" + (sectionBytes.Length > 0 ? $": {sectionBytes}" : ""));
    }

    /// The ground laid under what the car knocks over: under a bridge the road below for what stands there, the bridge's
    /// for what stands on it, and none where there is no ground (GameMeshInstances.KnockOver.cs).
    static void KnockGroundTest(Action<bool, string> check)
    {
        var problem = GameMeshInstances.SelfTestTiles();
        check(problem is null, "ground under what the car knocks over: on the road its prop stands on, over or under a bridge" + (problem is null ? "" : $": {problem}"));
    }

    /// Another region's dust and tyre marks put into the host's level (WheelEffects.cs); without the level (a root of the four
    /// packages above only) nothing to do.
    static void WheelEffectsTest(string root, string usmap, Action<bool, string> check)
    {
        var level = Path.Combine(root, Scenery.Persistent + ".umap");
        if (!File.Exists(level)) return;
        var problem = WheelEffects.SelfTest(level, usmap);
        check(problem is null, "wheel effects: Greece's set put into the host's level reads back, every other export as it was" + (problem is null ? "" : $": {problem}"));
    }

    /// GameMeshInstances: appending exports to the host cell. One export (a copy of the SplinesActor's
    /// Root, under a new name, with a new import) is appended and made a dependency of the actor; the saved package
    /// reloads with every original export's entry fields and data unchanged, the new export and both dependency lists
    /// read back, and saving the reloaded package reproduces it byte for byte. Cluster trees over random instances pass
    /// the stage-check tree checks.
    static void AppendTest(string root, Action<bool, string> check)
    {
        var path = HostPaths.Resolve(root, HostPaths.Cell);
        var pkg = new LegacyPackage(path);
        int n0 = pkg.ExportCount, i0 = pkg.ImportCount;
        int actor = Enumerable.Range(0, n0).Single(e => pkg.ExportClass(e) == "SplinesActor");
        int rootComp = Enumerable.Range(0, n0).Single(e => pkg.ExportOuter(e) == actor + 1 && pkg.ExportName(e) == "Root");
        var before = Enumerable.Range(0, n0).Select(e => (pkg.ExportName(e), pkg.ExportClass(e), pkg.ExportOuter(e), pkg.GetExportData(e), pkg.ExportDeps(e).Select(d => (d.kind, d.index)).ToList())).ToList();
        var actorDeps = pkg.ExportDeps(actor).Select(d => (d.kind, d.index)).ToList();
        int engine = pkg.FindImport("/Script/CoreUObject", "Package", 0, "/Script/Engine");
        int cls = pkg.FindOrAddImport("/Script/CoreUObject", "Class", engine, "AcrMgSelfTestClass");
        var data = pkg.GetExportData(rootComp);
        int added = pkg.AddExport(cls, 0, actor + 1, "AcrMgSelfTest", 2, 0, true, data);
        pkg.SetExportDeps(added - 1, [], [rootComp + 1], [cls], [actor + 1]);
        pkg.AddExportDep(actor, "CBS", added);
        var (h, u) = pkg.Save();
        var tmp = Path.Combine(Path.GetTempPath(), $"acrref-selftest-{Environment.ProcessId}");
        Directory.CreateDirectory(tmp);
        try
        {
            var file = Path.Combine(tmp, Path.GetFileName(path));
            File.WriteAllBytes(file, h);
            File.WriteAllBytes(Path.ChangeExtension(file, ".uexp"), u);
            var back = new LegacyPackage(file);
            bool same = Enumerable.Range(0, n0).All(e => back.ExportName(e) == before[e].Item1 && back.ExportClass(e) == before[e].Item2 && back.ExportOuter(e) == before[e].Item3
                && back.GetExportData(e).AsSpan().SequenceEqual(before[e].Item4)
                && (e == actor || back.ExportDeps(e).Select(d => (d.kind, d.index)).SequenceEqual(before[e].Item5)));
            var newDeps = back.ExportDeps(added - 1).Select(d => (d.kind, d.index)).ToList();
            bool appended = back.ExportCount == n0 + 1 && back.ImportCount == i0 + 1 && back.ExportName(added - 1) == "AcrMgSelfTest_1"
                && back.ExportClass(added - 1) == "AcrMgSelfTestClass" && back.ExportOuter(added - 1) == actor + 1 && back.GetExportData(added - 1).AsSpan().SequenceEqual(data)
                && newDeps.SequenceEqual([("CBS", rootComp + 1), ("SBC", cls), ("CBC", actor + 1)])
                && back.ExportDeps(actor).Select(d => (d.kind, d.index)).ToHashSet().SetEquals(actorDeps.Append(("CBS", added)));
            var (h2, u2) = back.Save();
            check(same && appended && h2.AsSpan().SequenceEqual(h) && u2.AsSpan().SequenceEqual(u),
                  $"LegacyPackage appended export: {Path.GetFileName(path)} {n0} -> {back.ExportCount} exports, original exports unchanged, the new one and the actor's dependency on it read back, re-save byte-identical");
        }
        finally { Directory.Delete(tmp, true); }
        var trees = new List<string>();
        bool ok = true;
        foreach (var (count, leaf) in new[] { (1, 1), (6, 1), (56, 1), (200, 79), (3000, 16), (5000, 1) })
        {
            var (problem, nodes) = GameMeshInstances.SelfTestTree(count, leaf, count);
            ok &= problem is null;
            trees.Add($"{count}/{leaf}: {nodes} nodes{(problem is null ? "" : $" ({problem})")}");
        }
        check(ok, $"cluster trees (instances/per leaf: nodes): {string.Join(", ", trees)}");
    }
}
