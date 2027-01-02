using System.Buffers.Binary;
using System.Text;
using AcrRef;
using CUE4Parse.Compression;
using CUE4Parse.Encryption.Aes;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports.Material;
using CUE4Parse.UE4.Assets.Exports.StaticMesh;
using CUE4Parse.UE4.Assets.Exports.Texture;
using CUE4Parse.UE4.Objects.Core.Misc;
using CUE4Parse.UE4.Versions;

namespace AcrTextures;

/// acr-textures --game <dir> --usmap <file> --oodle <dir> --out <dir> --list <file>
///   Reads files of the installed game for the app's 3D view, and only reads it. --list: a line for each, its /Game/ package
///   and, after a tab, the largest side its picture may have (0: any). The one of line n (from 0) is written as
///   <n>.dds    a Texture2D, in its own block compression, every mip down from that side, nothing converted
///   <n>.model  a StaticMesh, or a material alone (Model.cs)
///   --oodle: where the Oodle library is kept.
/// One that is not written has a line: "unread <package>: why".
internal static class Program
{
    static int Main(string[] args)
    {
        var named = new Dictionary<string, string>();
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i].StartsWith("--") && i + 1 < args.Length) named[args[i][2..]] = args[++i];
        }
        if (new[] { "game", "usmap", "oodle", "out", "list" }.Any(k => !named.ContainsKey(k)))
        {
            Console.Error.WriteLine("acr-textures --game <dir> --usmap <file> --oodle <dir> --out <dir> --list <file>");
            return 1;
        }
        try
        {
            Directory.CreateDirectory(named["out"]);
            using var game = Open(named["game"], named["usmap"], named["oodle"]);
            int n = 0;
            foreach (var line in File.ReadLines(named["list"]))
            {
                var f = line.Split('\t');
                Export(game, f[0], f.Length > 1 ? int.Parse(f[1]) : 0, Path.Combine(named["out"], $"{n++}"));
            }
            return 0;
        }
        catch (Exception e)
        {
            Console.Error.WriteLine($"{e.GetType().Name}: {e.Message}");
            return 2;
        }
    }

    static DefaultFileProvider Open(string game, string usmap, string oodleDir)
    {
        Directory.CreateDirectory(oodleDir);
        var oodle = Path.Combine(oodleDir, OodleFile.LibraryName);
        OodleHelper.Initialize(OodleFile.Ready(oodle, p => OodleHelper.DownloadOodleDll(ref p!), Console.Error.WriteLine));
        var provider = new DefaultFileProvider(Path.Combine(game, "acr", "Content", "Paks"), SearchOption.TopDirectoryOnly,
            new VersionContainer(EGame.GAME_UE5_6), StringComparer.OrdinalIgnoreCase);
        provider.MappingsContainer = new FileUsmapTypeMappingsProvider(usmap, StringComparer.OrdinalIgnoreCase);
        provider.Initialize();
        provider.SubmitKey(new FGuid(), new FAesKey(new byte[32]));
        provider.PostMount();
        if (provider.Files.Count == 0) throw new InvalidOperationException("no file of the game could be read");
        return provider;
    }

    static void Export(DefaultFileProvider game, string package, int most, string to)
    {
        var file = "acr/Content/" + package["/Game/".Length..] + ".uasset";
        try
        {
            if (!game.Files.ContainsKey(file)) throw new FileNotFoundException("not in the game files that could be opened");
            var exports = game.LoadPackage(file).GetExports().ToList();
            if (exports.OfType<UStaticMesh>().FirstOrDefault() is { } mesh) File.WriteAllBytes(to + ".model", Model.Write(game, package, mesh));
            else if (exports.OfType<UMaterialInterface>().FirstOrDefault() is { } material) File.WriteAllBytes(to + ".model", Model.Write(material));
            else File.WriteAllBytes(to + ".dds", Read(exports.OfType<UTexture2D>().FirstOrDefault(), most));
        }
        catch (Exception e) { Console.WriteLine($"unread {package}: {e.Message.ReplaceLineEndings(" ")}"); }
    }

    static byte[] Read(UTexture2D? tex, int most)
    {
        if (tex?.PlatformData is not { } data) throw new InvalidDataException("no Texture2D in it");
        if (data.VTData is not null) throw new InvalidDataException("a virtual texture");
        uint dxgi = data.PixelFormat.ToString() switch
        {
            "PF_DXT1" => 71, "PF_DXT5" => 77, "PF_BC7" => 98, "PF_BC4" => 80, "PF_BC5" => 83, "PF_B8G8R8A8" => 87, "PF_G8" => 61,
            var other => throw new InvalidDataException($"its format is {other}"),
        };
        // the largest mips can be in a file of their own that is not there: from the first one that is
        var mips = data.Mips.SkipWhile(m => m.BulkData?.Data is not { Length: > 0 }).TakeWhile(m => m.BulkData?.Data is { Length: > 0 }).ToList();
        if (mips.Count == 0) throw new InvalidDataException("no mip could be read");
        int small = most <= 0 ? 0 : mips.FindIndex(m => Math.Max(m.SizeX, m.SizeY) <= most);
        mips = mips.Skip(small < 0 ? mips.Count - 1 : small).ToList();
        return Dds(tex.SRGB && (dxgi is 71 or 77 or 87 or 98) ? dxgi + (dxgi == 87 ? 4u : 1u) : dxgi, mips[0].SizeX, mips[0].SizeY, mips.Select(m => m.BulkData!.Data!).ToList());
    }

    /// A DDS file (DX10 header) of these mips, the largest first.
    internal static byte[] Dds(uint dxgi, int w, int h, IReadOnlyList<byte[]> mips)
    {
        var o = new byte[148 + mips.Sum(m => m.Length)];
        void U32(int at, uint v) => BinaryPrimitives.WriteUInt32LittleEndian(o.AsSpan(at), v);
        U32(0, 0x20534444); U32(4, 124);
        U32(8, 0xA1007);   // caps, height, width, pixel format, mip count, linear size
        U32(12, (uint)h); U32(16, (uint)w); U32(20, (uint)mips[0].Length); U32(28, (uint)mips.Count);
        U32(76, 32); U32(80, 4); Encoding.ASCII.GetBytes("DX10").CopyTo(o, 84);
        U32(108, 0x401008);   // complex, texture, mipmap
        U32(128, dxgi); U32(132, 3); U32(140, 1);   // a 2D texture, one of them
        int at = 148;
        foreach (var m in mips) { m.CopyTo(o, at); at += m.Length; }
        return o;
    }
}
