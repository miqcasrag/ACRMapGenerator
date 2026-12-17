namespace AcrRef;

/// fork extension: Linux. The builder's fixed game paths are written Windows-style (acr\Content\...). On Linux the
/// separator is '/' and a '\' is part of a file name, so they go through P: on Windows it changes nothing.
internal static class PortablePaths
{
    public static string P(string windowsPath) => windowsPath.Replace('\\', Path.DirectorySeparatorChar);
}
