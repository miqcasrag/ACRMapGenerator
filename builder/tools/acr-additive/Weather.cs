using Newtonsoft.Json.Linq;

namespace AcrAdditive;

/// fork extension: the weather a stage draws from, as one of the game's regions (the spec's Weather). Without it, a stage
/// keeps its templates' (Wales: rain 43%, clear 4%). With it, its DT_Tracks row takes a vanilla stage's of that region:
/// WeatherTypesDistribution (how often each weather type comes up: clear, clouds, rain, fog, snow) and
/// OptimalAirTemperature, and each DT_TracksVariants row its WeatherConfig (the region's temperatures by time of day, how
/// wet the road gets, whether it snows).
internal static class Weather
{
    /// region (the game's location) -> the vanilla track and variant rows whose weather fields a stage copies
    public static readonly Dictionary<string, (string track, string variant)> Regions = new(StringComparer.OrdinalIgnoreCase)
    {
        ["Wales"] = ("WalesS4HafrenSouth", "WelesS4HafrenSouthFullForward"),
        ["Greece"] = ("GreeceS4Loutraki", "GreeceS4LoutrakiFullForward"),
        ["Alsace"] = ("Munster", "AlsaceS2MunsterFullForward"),
        ["MonteCarlo"] = ("MonteCarloS1Bollene", "MonteCarloS1BolleneFullForward"),
        ["Sweden"] = ("SwedenS1Vargasen", "SwedenS1VargasenFullForward"),
        ["Livigno"] = ("LivignoTestTrack01", "LivignoTestTrack01FullForward"),
    };
    public static readonly string[] TrackFields = ["WeatherTypesDistribution", "OptimalAirTemperature"];
    public static readonly string[] VariantFields = ["WeatherConfig"];

    static (string track, string variant) Region(StageSpec s) =>
        Regions.TryGetValue(s.Weather!, out var r) ? r
        : throw new InvalidOperationException($"{s.Id}: Weather '{s.Weather}' is not one of {string.Join(", ", Regions.Keys)}");

    /// The weather fields of every spec with a Weather, after its rows were added (Registry.Run).
    public static void Apply(IEnumerable<StageSpec> specs, Dictionary<string, DbTable> t, Schema schema)
    {
        foreach (var s in specs.Where(s => s.Weather is not null))
        {
            var (track, variant) = Region(s);
            foreach (var f in TrackFields)
                Copy(t["Tracks"][track], t["Tracks"][s.Id], schema.IndexOf("DBTrack", f));
            foreach (var v in s.Variants)
                foreach (var f in VariantFields)
                    Copy(t["TracksVariants"][variant], t["TracksVariants"][v.Row], schema.IndexOf("DBTrackVariant", f));
            Console.WriteLine($"  weather {s.Id}: {s.Weather} (as {track})");
        }
    }

    /// A property as the source row has it, unset (the default) included: Sweden's OptimalAirTemperature 0 is not serialized.
    static void Copy(DbTable.Row from, DbTable.Row to, int index)
    {
        var v = from.Values.FirstOrDefault(x => x.Index == index);
        if (v is { Zero: false }) { to.Set(index, (byte[])v.Bytes.Clone()); return; }
        to.Values.RemoveAll(x => x.Index == index);
        if (v is not null) { to.Values.Add(new DbTable.Value { Index = index, Zero = true }); to.Values.Sort((a, b) => a.Index.CompareTo(b.Index)); }
        to.Raw = null;
    }

    /// verify: the stage's track and variants carry its region's weather fields as the vanilla rows have them.
    public static void Check(StageSpec s, Dictionary<string, string> tracks, Dictionary<string, string> variants,
                             Dictionary<string, string> vanTracks, Dictionary<string, string> vanVariants, Action<bool, string> C)
    {
        if (s.Weather is null || !Regions.TryGetValue(s.Weather, out var r)) { C(s.Weather is null, $"  {s.Id}: weather {s.Weather ?? "the template's"}"); return; }
        static bool Same(JObject mine, JObject van, string[] fields) => fields.All(f => JToken.DeepEquals(mine[f], van[f]));
        var track = JObject.Parse(tracks[s.Id]);
        var variant = JObject.Parse(vanVariants[r.variant]);
        C(Same(track, JObject.Parse(vanTracks[r.track]), TrackFields) && s.Variants.All(v => Same(JObject.Parse(variants[v.Row]), variant, VariantFields)),
          $"  {s.Id}: weather {s.Weather} (distribution {track["WeatherTypesDistribution"]?["Row"]}, {track["OptimalAirTemperature"] ?? 0} °C, config of {r.variant} on {s.Variants.Count} variant(s))");
    }
}
