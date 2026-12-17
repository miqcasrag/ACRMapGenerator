using System.Buffers.Binary;

namespace AcrRef;

/// (fork extension, GameMeshInstances) LegacyPackage, continued: appending exports and giving an export a new preload
/// dependency list. LegacyPackage.cs only calls in here (ExportDeps, SetDep, Save); a package with nothing appended is
/// saved exactly as before.
///
/// An appended export gets an export map entry, its data, an empty depends-map slot and, once SetExportDeps gives it
/// one, a preload dependency list appended after the existing ones. Save grows each region at its end (export map,
/// depends map, preload dependencies) and shifts the offsets behind it, which needs the layout retoc writes after the
/// export map (CheckGrowable). Linked into acr-additive with LegacyPackage.cs.
internal sealed partial class LegacyPackage
{
    readonly List<int> _preloadExtra = new();   // dependency lists appended after the original ones

    // _header keeps the counts as read: SetDep only writes inside the preload dependencies
    int OrigExportCount => HeaderField("ExportCount");
    int OrigPreloadCount => HeaderField("PreloadDependencyCount");

    /// ExportDeps for an export whose list was appended by SetExportDeps: positions are ~(index in the appended lists).
    List<(string kind, int pos, int index)> AppendedDeps(int e, int first)
    {
        string[] kinds = ["SBS", "CBS", "SBC", "CBC"];
        var res = new List<(string, int, int)>();
        int x = first - OrigPreloadCount;
        for (int k = 0; k < 4; k++)
            for (int n = BinaryPrimitives.ReadInt32LittleEndian(_exports[e].AsSpan(80 + k * 4)); n > 0; n--, x++)
                res.Add((kinds[k], ~x, _preloadExtra[x]));
        return res;
    }

    /// Gives export e a new preload dependency list, appended after the existing ones (an edited export's old list
    /// stays in place, unreferenced, as the zen conversion reads each export's own range only). Lists in the order of
    /// the export map's counts (see ExportDeps).
    public void SetExportDeps(int e, IReadOnlyList<int> sbs, IReadOnlyList<int> cbs, IReadOnlyList<int> sbc, IReadOnlyList<int> cbc)
    {
        var entry = _exports[e];
        BinaryPrimitives.WriteInt32LittleEndian(entry.AsSpan(76), OrigPreloadCount + _preloadExtra.Count);
        int k = 0;
        foreach (var list in new[] { sbs, cbs, sbc, cbc })
        {
            _preloadExtra.AddRange(list);
            BinaryPrimitives.WriteInt32LittleEndian(entry.AsSpan(80 + 4 * k++), list.Count);
        }
    }

    /// Adds one dependency of `kind` (SBS, CBS, SBC, CBC) to export e (its list is moved, SetExportDeps).
    public void AddExportDep(int e, string kind, int index) => AddExportDeps(e, kind, [index]);

    /// Several at once: the list is moved once, not once per dependency.
    public void AddExportDeps(int e, string kind, IEnumerable<int> indices)
    {
        var deps = ExportDeps(e);
        List<int> Of(string k) => deps.Where(d => d.kind == k).Select(d => d.index).ToList();
        var lists = new Dictionary<string, List<int>> { ["SBS"] = Of("SBS"), ["CBS"] = Of("CBS"), ["SBC"] = Of("SBC"), ["CBC"] = Of("CBC") };
        if (!lists.TryGetValue(kind, out var l)) throw new ArgumentException($"dependency kind {kind}");
        l.AddRange(indices);
        SetExportDeps(e, lists["SBS"], lists["CBS"], lists["SBC"], lists["CBC"]);
    }

    /// Appends an export (export map entry + data, an empty depends-map slot, no preload dependencies until
    /// SetExportDeps) and returns its package index (1-based). The object name goes into the export-data name range
    /// (AddExportName), as IoStore keeps export names there.
    public int AddExport(int classIndex, int templateIndex, int outerIndex, string name, int number, uint flags, bool notForServer, byte[] data)
    {
        var entry = new byte[ExportSize];
        BinaryPrimitives.WriteInt32LittleEndian(entry.AsSpan(0), classIndex);
        BinaryPrimitives.WriteInt32LittleEndian(entry.AsSpan(8), templateIndex);
        BinaryPrimitives.WriteInt32LittleEndian(entry.AsSpan(12), outerIndex);
        _exports.Add(entry);   // before AddExportName, which remaps the name indices of every entry
        _exportData.Add(data);
        BinaryPrimitives.WriteInt32LittleEndian(entry.AsSpan(16), AddExportName(name));
        BinaryPrimitives.WriteInt32LittleEndian(entry.AsSpan(20), number);
        BinaryPrimitives.WriteUInt32LittleEndian(entry.AsSpan(24), flags);
        BinaryPrimitives.WriteInt32LittleEndian(entry.AsSpan(52), notForServer ? 1 : 0);
        BinaryPrimitives.WriteInt32LittleEndian(entry.AsSpan(76), -1);   // no preload dependencies yet
        return _exports.Count;
    }

    /// An export's 96-byte export map entry, as read or appended (ServicePark.Probe prints its fields).
    public byte[] ExportEntry(int e) => _exports[e];

    /// The FPackageIndex of an import with these fields, or 0.
    public int FindImport(string classPackage, string className, int outerIndex, string objectName)
    {
        for (int i = 0; i < _imports.Count; i++)
            if (ImportClassPackage(i) == classPackage && ImportClassName(i) == className && ImportOuter(i) == outerIndex && ImportName(i) == objectName)
                return -i - 1;
        return 0;
    }

    /// FindImport, else AddImport.
    public int FindOrAddImport(string classPackage, string className, int outerIndex, string objectName)
        => FindImport(classPackage, className, outerIndex, objectName) is var i and not 0 ? i : AddImport(classPackage, className, outerIndex, objectName);

    // ---- Save ----------------------------------------------------------------------------------------------------

    /// How Save grows the header: appended exports grow the export map (dExp) and the depends map (dDep, an empty
    /// list each), appended dependency lists the preload dependencies (dPre); each region is grown at its end.
    readonly record struct Grow(int DExp, int DDep, int DPre, int RegAt, int PreEnd)
    {
        public int Size => DExp + DDep + DPre;
        public bool None => DExp + DPre == 0;
    }

    Grow Growth()
    {
        int newExports = _exports.Count - OrigExportCount;
        var g = new Grow(newExports * ExportSize, 4 * newExports, 4 * _preloadExtra.Count,
            HeaderField("AssetRegistryDataOffset"), HeaderField("PreloadDependencyOffset") + 4 * OrigPreloadCount);
        if (!g.None) CheckGrowable(g.RegAt, g.PreEnd);
        return g;
    }

    /// The extra shift of a header offset v (one at or after the export map) behind the grown regions.
    int ShiftOf(int v, Grow g) => g.None ? 0 : (v >= _exportsEnd ? g.DExp : 0) + (v >= g.RegAt ? g.DDep : 0) + (v >= g.PreEnd ? g.DPre : 0);

    /// Copies the header after the export map to h at p: verbatim with nothing appended, else with the depends map's
    /// empty slots and the appended dependency lists inserted.
    void CopyTail(byte[] h, int p, Grow g)
    {
        if (g.None) { _header.AsSpan(_exportsEnd, _totalHeaderSize - _exportsEnd).CopyTo(h.AsSpan(p)); return; }
        _header.AsSpan(_exportsEnd, g.RegAt - _exportsEnd).CopyTo(h.AsSpan(p)); p += g.RegAt - _exportsEnd + g.DDep;   // depends map + empty slots
        _header.AsSpan(g.RegAt, g.PreEnd - g.RegAt).CopyTo(h.AsSpan(p)); p += g.PreEnd - g.RegAt;
        foreach (var dep in _preloadExtra) { BinaryPrimitives.WriteInt32LittleEndian(h.AsSpan(p), dep); p += 4; }
        _header.AsSpan(g.PreEnd, _totalHeaderSize - g.PreEnd).CopyTo(h.AsSpan(p));
    }

    /// ExportCount, PreloadDependencyCount and the generations' export counts, when anything was appended.
    void WriteGrownCounts(byte[] h, Grow g)
    {
        if (g.None) return;
        BinaryPrimitives.WriteInt32LittleEndian(h.AsSpan(_fieldPos["ExportCount"]), _exports.Count);
        BinaryPrimitives.WriteInt32LittleEndian(h.AsSpan(_fieldPos["PreloadDependencyCount"]), OrigPreloadCount + _preloadExtra.Count);
        foreach (var pos in _generationsPos) BinaryPrimitives.WriteInt32LittleEndian(h.AsSpan(pos), _exports.Count);
    }

    /// Appending exports or dependency lists needs the header layout retoc writes after the export map (cell maps
    /// empty, depends map, asset registry data, preload dependencies, then data resources or the end).
    void CheckGrowable(int regAt, int preEnd)
    {
        int dependsAt = HeaderField("DependsOffset");
        int afterPre = HeaderField("DataResourceOffset") is var dr and > 0 ? dr : _totalHeaderSize;
        if (dependsAt != _exportsEnd || HeaderField("CellExportCount") != 0 || HeaderField("CellImportCount") != 0
            || regAt != dependsAt + 4 * OrigExportCount || HeaderField("PreloadDependencyOffset") < regAt || preEnd != afterPre
            || BinaryPrimitives.ReadInt64LittleEndian(_header.AsSpan(_fieldPos["PayloadTocOffset"])) > 0)
            throw new NotSupportedException($"{PackageName}: header layout after the export map not as expected; cannot append exports");
    }
}
