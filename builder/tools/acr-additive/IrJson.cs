using System.Collections.Concurrent;
using System.Text;
using System.Text.Json;
using Newtonsoft.Json.Linq;

namespace AcrAdditive;

/// fork extension: a Stage IR's stage.json as the menu reads it, without its "objects" block (the scenery's instances:
/// 72 MB in a 35 km stage, read by stage-build only) and read once per run. The registry, menu-locations and verify read a
/// stage's name, route, timing and surfaces from it several times each: parsing the whole file every time took 41 s, 13 s
/// and 35 s for eight stages of 3-35 km, this 1.3 s, 1.1 s and 9.6 s, the tables and menu pictures byte for byte the same.
internal static class IrJson
{
    static readonly ConcurrentDictionary<(string path, DateTime written, long length), JObject> Read = new();

    /// The top-level properties of stage.json but "objects" (skipped unparsed).
    public static JObject Load(string path)
    {
        var f = new FileInfo(path);
        return Read.GetOrAdd((f.FullName, f.LastWriteTimeUtc, f.Length), _ => Parse(f.FullName));
    }

    static JObject Parse(string path)
    {
        // System.Text.Json finds each property's value and skips "objects" without reading its numbers; Newtonsoft
        // parses the others, as JObject.Parse would the whole file
        var bytes = File.ReadAllBytes(path);
        int at = bytes.AsSpan().StartsWith(Bom) ? Bom.Length : 0;
        var r = new Utf8JsonReader(bytes.AsSpan(at));
        if (!r.Read() || r.TokenType != JsonTokenType.StartObject) throw new InvalidDataException($"{path}: not a JSON object");
        var o = new JObject();
        while (r.Read() && r.TokenType == JsonTokenType.PropertyName)
        {
            var name = r.GetString()!;
            r.Read();
            long from = r.TokenStartIndex;
            r.Skip();   // a value's last token: its end, or for an object or array its closing bracket
            if (name != "objects") o[name] = JToken.Parse(Encoding.UTF8.GetString(bytes, at + (int)from, (int)(r.BytesConsumed - from)));
        }
        return o;
    }

    static readonly byte[] Bom = [0xEF, 0xBB, 0xBF];
}
