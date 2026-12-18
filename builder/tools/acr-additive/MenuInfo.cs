using System.Buffers.Binary;
using Newtonsoft.Json.Linq;

namespace AcrAdditive;

/// fork extension: what the menu's info panel says of a stage that is its own, not its clone template's (Hafren South).
/// Today the start location: DT_TracksVariants.StartLocation, GeoCoordinates {Latitude, Longitude} as int64 in degrees x
/// 360000 (1/100 arc-second; Hafren South 18883245 / -1328726 = 52.4535 N, 3.6909 W), from the spec's Variants[].Start.
/// The encoding is checked first by a round trip of the template's own value: when it does not come back byte for byte
/// the template's value stays, with a message.
internal static class MenuInfo
{
    public const double GeoScale = 360000;

    public static long ToGeo(double degrees) => (long)Math.Round(degrees * GeoScale);

    /// A start the registry writes: finite, latitude within ±90 and longitude within ±180.
    public static bool Valid(StageSpec.GeoSpec g) =>
        double.IsFinite(g.Latitude) && double.IsFinite(g.Longitude) && Math.Abs(g.Latitude) <= 90 && Math.Abs(g.Longitude) <= 180;

    /// GeoCoordinates as an unversioned struct: a zero coordinate is a zero slot, the others int64 LE.
    public static byte[] Geo(long lat, long lon)
    {
        using var ms = new MemoryStream();
        using var w = new BinaryWriter(ms);
        AcrRef.Unv.WriteHeader(w, [new(0, lat == 0), new(1, lon == 0)]);
        if (lat != 0) w.Write(lat);
        if (lon != 0) w.Write(lon);
        return ms.ToArray();
    }

    /// The (lat, lon) of a GeoCoordinates value; a slot left out or zero is 0.
    public static (long lat, long lon) ReadGeo(byte[] b)
    {
        int p = 0;
        long lat = 0, lon = 0;
        foreach (var slot in AcrRef.Unv.ReadHeader(b, ref p))
        {
            if (slot.Zero) continue;
            long v = BinaryPrimitives.ReadInt64LittleEndian(b.AsSpan(p)); p += 8;
            if (slot.Index == 0) lat = v; else if (slot.Index == 1) lon = v;
            else throw new InvalidDataException($"GeoCoordinates has no field {slot.Index}");
        }
        if (p != b.Length) throw new InvalidDataException("GeoCoordinates has trailing bytes");
        return (lat, lon);
    }

    /// Does Geo give back each template's StartLocation byte for byte? Rows as loaded, so a mod whose copy wins is checked as it is.
    public static bool SelfCheck(IEnumerable<string> templates, DbTable vars, int idx)
    {
        foreach (var row in templates.Distinct())
        {
            bool ok;
            try
            {
                var v = vars[row].Values.FirstOrDefault(x => x.Index == idx);
                // the round trip proves two 8-byte slots; plausible degrees x 360000 rule out a double read as an int64
                ok = v is { Zero: false } && ReadGeo(v.Bytes) is var (lat, lon) && (lat, lon) != (0, 0)
                     && Math.Abs(lat) <= 90 * GeoScale && Math.Abs(lon) <= 180 * GeoScale && Geo(lat, lon).AsSpan().SequenceEqual(v.Bytes);
            }
            catch (Exception) { ok = false; }
            if (!ok) { Console.WriteLine($"menu start: the encoding does not match the game's own ({row}); start locations kept as the template's"); return false; }
        }
        return true;
    }

    /// The registry's part (Registry.Run, after the rows are added): each variant with a Start gets it.
    public static void Apply(IEnumerable<StageSpec> specs, Dictionary<string, DbTable> t, Schema schema)
    {
        var with = specs.SelectMany(s => s.Variants.Where(v => v.Start is not null).Select(v => (s, v))).ToList();
        foreach (var (_, v) in with.Where(x => !Valid(x.v.Start!)))
            Console.WriteLine($"  menu {v.Row}: start {v.Start!.Latitude}, {v.Start.Longitude} is not a place; the template's kept");
        with = with.Where(x => Valid(x.v.Start!)).ToList();
        if (with.Count == 0) return;
        var vars = t["TracksVariants"];
        int idx;
        try { idx = schema.IndexOf("DBTrackVariant", "StartLocation"); }
        catch (KeyNotFoundException) { Console.WriteLine("menu start: no StartLocation in the mappings; start locations kept as the template's"); return; }
        if (!SelfCheck(with.Select(x => x.v.Template), vars, idx)) return;
        foreach (var (s, v) in with)
        {
            var g = v.Start!;
            vars[v.Row].Set(idx, Geo(ToGeo(g.Latitude), ToGeo(g.Longitude)));
            Console.WriteLine($"  menu {v.Row}: start {g.Latitude:0.0000}, {g.Longitude:0.0000}");
        }
    }

    /// verify: a variant with a Start has it (degrees x 360000), or the template's when the registry left it (said on the line).
    public static void Check(StageSpec s, Dictionary<string, string> variants, Dictionary<string, string> vanVariants, Action<bool, string> C)
    {
        foreach (var v in s.Variants.Where(v => v.Start is not null))
        {
            static (long, long)? Of(string? json) =>
                json is null ? null : JObject.Parse(json)["StartLocation"] is JObject g ? ((long?)g["Latitude"] ?? 0, (long?)g["Longitude"] ?? 0) : (0, 0);
            var got = Of(variants.GetValueOrDefault(v.Row));
            var want = (ToGeo(v.Start!.Latitude), ToGeo(v.Start.Longitude));
            bool own = Valid(v.Start) && got == want, asTemplate = !own && got is not null && got == Of(vanVariants.GetValueOrDefault(v.Template));
            C(own || asTemplate, $"  {v.Row}: start {got?.Item1} / {got?.Item2} (want {want.Item1} / {want.Item2})" +
              (asTemplate ? " (the template's: left by the registry, see its message)" : ""));
        }
    }
}
