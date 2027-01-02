using System.Reflection.PortableExecutable;
using System.Runtime.Intrinsics.X86;
using System.Security.Cryptography;

namespace AcrRef;

/// The Oodle library beside a tool, checked before it is loaded (fork extension, #292). CUE4Parse only looks whether the
/// file is there, and writes a download straight into it: one cut short, or damaged since, was loaded at every run after.
///
/// A file that is not the one CUE4Parse downloads may be damaged or the user's own (docs/troubleshooting.md, offline),
/// and nothing in it tells which. So it is never deleted: a download that is right takes its place and it stays as
/// `.other`; without one (offline, blocked) it is used as it is, with a warning.
///
/// That library does not run on a CPU without AVX2 and BMI2 (before about 2013): it stops with 0xC000001D (#328). There
/// the tools load one already on the PC instead: the one retoc uses, or an older one beside either tool.
internal static class OodleFile
{
    /// What the CUE4Parse of CueVersion downloads: both change with the PackageReference (tests/test_builder_constants.py).
    public const string CueVersion = "1.2.2.202610";
    public const string Sha256 = "cba19529d0a3b5ec9c630e95652af01e123ae29a34a8a5f7507f5bcf23d9e82b";

    /// retoc's Oodle library, which it downloads beside itself: work\bin\bin, next to work\bin\acr-ref and acr-additive.
    /// On Linux retoc downloads the .so there instead; the tools use that one, nothing is downloaded here.
    static readonly string RetocName = OperatingSystem.IsWindows() ? "oo2core_9_win64.dll" : "liboo2core_9_lin64.so";

    /// The library's name beside a tool here: the one CUE4Parse names on Windows, retoc's Linux one elsewhere.
    public static string LibraryName => OperatingSystem.IsWindows() ? OodleHelper.OODLE_NAME_CURRENT : RetocName;

    static readonly TimeSpan AskAgain = TimeSpan.FromDays(1);

    /// The library to load: `path`, made sure to be there, or on an old CPU another one that runs on it. `download`
    /// writes the library to the path given, true when it did.
    public static string Ready(string path, Func<string, bool> download, Action<string> say, string expected = Sha256, bool? oldCpu = null)
    {
        if (!OperatingSystem.IsWindows())
        {
            // Linux: the .so is not downloaded here (the Windows one would not load, and its hash is not this one).
            // retoc's own is used, as on an old CPU: found beside retoc or the tools, nothing moved or replaced.
            return ForOldCpu(path, say, expected);
        }
        if (oldCpu ?? !(Avx2.IsSupported && Bmi2.IsSupported)) return ForOldCpu(path, say, expected);
        Expected(path, download, say, expected);
        return path;
    }

    /// Nothing is downloaded, moved or replaced: the file is loaded from where it is.
    static string ForOldCpu(string path, Action<string> say, string expected)
    {
        var own = Path.GetDirectoryName(Path.GetFullPath(path))!;
        var bin = Path.GetDirectoryName(own) ?? own;
        var name = Path.GetFileName(path);
        var found = new[] { Path.Combine(bin, "bin", RetocName) }
            .Concat(new[] { own, Path.Combine(bin, "acr-ref"), Path.Combine(bin, "acr-additive") }
                .SelectMany(d => new[] { Path.Combine(d, name), Path.Combine(d, name + ".other") }))
            .FirstOrDefault(f => Hash(f) is { } h && h != expected && IsWhole(f));
        if (found is null)
            throw new InvalidOperationException(
                "this PC's CPU has no AVX2 and BMI2 (it is from before about 2013), and the Oodle library these tools download needs "
                + $"them. Another one is used there, retoc's, but it is not at {Path.Combine(bin, "bin", RetocName)} (docs/troubleshooting.md)");
        say($"this CPU has no AVX2 and BMI2: using the Oodle library {found}");
        return found;
    }

    /// A 64-bit DLL with all of its sections there (one cut short has not).
    static bool IsWhole(string path)
    {
        try
        {
            using var f = File.OpenRead(path);
            using var pe = new PEReader(f);
            return pe.PEHeaders.CoffHeader.Machine == Machine.Amd64
                && pe.PEHeaders.SectionHeaders.All(s => (long)s.PointerToRawData + s.SizeOfRawData <= f.Length);
        }
        catch (BadImageFormatException)
        {
            // an ELF (Linux): the reader is for PE. Whole when it has a size: a cut short download has none to speak of.
            try { return new FileInfo(path).Length >= (1 << 20); } catch (IOException) { return false; }
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return false; }
    }

    static void Expected(string path, Func<string, bool> download, Action<string> say, string expected)
    {
        var have = Hash(path);
        if (have == expected) return;
        // kept for want of a better one: said at each run, a new download tried once a day (a build runs the tool often)
        var kept = path + ".kept";
        if (have is not null && File.Exists(kept) && File.ReadAllText(kept) == have
            && DateTime.UtcNow - File.GetLastWriteTimeUtc(kept) < AskAgain)
        {
            say(KeptNote(path));
            return;
        }
        if (have is not null) say($"{path} is not the Oodle library expected here (damaged, or another version): downloading it");

        var part = $"{path}.{Environment.ProcessId}.part";
        try
        {
            var got = Fetch(part, download, expected);
            if (got == expected || (got is not null && have is null))
            {
                if (got != expected) say($"the Oodle library downloaded is not the one expected (SHA-256 {got}): using it");
                if (have is not null) File.Move(path, path + ".other", overwrite: true);
                File.Move(part, path, overwrite: true);
                File.Delete(kept);
                if (have is not null) say($"replaced; the file that was there is now {path}.other");
                return;
            }
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            if (!File.Exists(path)) throw; // nothing to go on with
            say($"could not replace {path}: {e.Message}");
        }
        finally
        {
            TryDelete(part);
        }
        if (have is null) throw new InvalidOperationException("could not download the Oodle runtime");
        try { File.WriteAllText(kept, have); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { } // asked again at the next run
        say(KeptNote(path));
    }

    /// Downloads to `part`, a second time when it is not what is expected. Its hash: the expected one, or another that
    /// came twice the same (so not damaged on the way: the release changed); null without either.
    static string? Fetch(string part, Func<string, bool> download, string expected)
    {
        string? first = null;
        for (int i = 0; i < 2; i++)
        {
            TryDelete(part);
            if (!download(part) || Hash(part) is not { } got) return null;
            if (got == expected || got == first) return got;
            first = got;
        }
        return null;
    }

    static string KeptNote(string path) =>
        $"WARNING: {path} is not the Oodle library expected here, and no other could be downloaded: using it. "
        + "If a tool crashes, delete this file and try again with internet on.";

    static string? Hash(string path)
    {
        if (!File.Exists(path)) return null;
        using var f = File.OpenRead(path);
        return Convert.ToHexStringLower(SHA256.HashData(f));
    }

    static void TryDelete(string path)
    {
        try { File.Delete(path); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
    }
}
