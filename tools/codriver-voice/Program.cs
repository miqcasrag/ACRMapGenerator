// The co-driver's recorded calls out of Assetto Corsa Rally's pacenote bank (FMB_Pacenotes.assets.bank, FMOD
// FSB5 inside), as .ogg files, one folder per voice. The bank holds the whole set of calls once per voice (language /
// co-driver), one after the other in name order, so a voice starts where the names go back to the start of the
// alphabet. Names: PN_<call>_Any_<Any|Start|Mid|End>_<take>.
//
// usage: codriver-voice <bank> <out dir> <voices: 3,4,5 | all>
//        codriver-voice <bank> --list          the voices and how many calls each has
using Fmod5Sharp;

if (args.Length < 2)
{
    Console.Error.WriteLine("usage: codriver-voice <bank> <out dir> <voices: 3,4,5 | all> | <bank> --list");
    return 2;
}
var bytes = File.ReadAllBytes(args[0]);
var list = args[1] == "--list";
var outDir = list ? "" : args[1];
HashSet<int>? want = list || args.Length < 3 || args[2] == "all" ? null : args[2].Split(',').Select(int.Parse).ToHashSet();
var counts = new SortedDictionary<int, int>();
int done = 0;
for (int i = 0; i + 4 < bytes.Length; i++)
{
    if (bytes[i] != 'F' || bytes[i + 1] != 'S' || bytes[i + 2] != 'B' || bytes[i + 3] != '5') continue;
    var shdr = BitConverter.ToInt32(bytes, i + 12);
    var nsz = BitConverter.ToInt32(bytes, i + 16);
    var dsz = BitConverter.ToInt32(bytes, i + 20);
    var len = 0x3C + shdr + nsz + dsz;
    var chunk = bytes.AsSpan(i, Math.Min(len, bytes.Length - i)).ToArray();
    i += len - 1;
    if (!FsbLoader.TryLoadFsbFromByteArray(chunk, out var fsb) || fsb is null || fsb.Samples.Count < 100) continue;
    int voice = 1;
    string prev = "";
    foreach (var s in fsb.Samples)
    {
        var name = s.Name ?? "";
        if (string.CompareOrdinal(name, prev) < 0 && name.StartsWith("PN_A")) voice++;
        prev = name;
        counts[voice] = counts.GetValueOrDefault(voice) + 1;
        if (list || (want is not null && !want.Contains(voice))) continue;
        if (!s.RebuildAsStandardFileFormat(out var data, out var ext) || data is null) continue;
        var dir = Path.Combine(outDir, $"voice{voice:00}");
        Directory.CreateDirectory(dir);
        File.WriteAllBytes(Path.Combine(dir, $"{name}.{ext}"), data);
        done++;
    }
}
foreach (var (v, n) in counts) Console.WriteLine($"voice{v:00} {n}");
if (!list) Console.WriteLine($"{done} sounds -> {outDir}");
return 0;
