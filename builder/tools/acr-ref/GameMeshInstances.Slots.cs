using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension: a game mesh in other materials slot by slot (acr_render.materials: the game's crowd in the material of
/// a pose, its van in the ambulance's livery). Where one material overrides every slot, a list does slot by slot: its
/// key is the paths joined with "|", empty where the slot keeps its own.
internal sealed partial class GameMeshInstances
{
    /// acr_render.materials as a key, null without it (or with nothing in it).
    public static string? SlotKey(JsonObject acrRender)
    {
        if (acrRender["materials"] is not JsonArray a) return null;
        var paths = a.Select(x => x?.GetValue<string>() ?? "").ToArray();
        return paths.All(p => p.Length == 0) ? null : string.Join('|', paths) + (paths.Length == 1 ? "|" : "");
    }

    /// The material each of the mesh's slots is drawn with: `material` in all of them, a slot list's (or the slot's own
    /// past its end and where it has none), or the mesh's own.
    static string?[] SlotMaterials(string? material, string?[] own)
    {
        if (material is null) return own;
        if (!material.Contains('|')) return Enumerable.Repeat<string?>(material, Math.Max(1, own.Length)).ToArray();
        var list = material.Split('|');
        return own.Select((m, i) => SlotMaterial(list, i) ?? m).ToArray();
    }

    /// A slot list's material for slot i; null: the slot's own.
    public static string? SlotMaterial(string[]? list, int i) => list is not null && i < list.Length && list[i].Length > 0 ? list[i] : null;

    /// OverrideMaterials: the import of each slot's material, 0 (the mesh's own) where a slot list has none.
    static int[]? Overrides(string? material, MeshInfo info, Func<string, int> import)
    {
        if (material is null) return null;
        if (!material.Contains('|')) return Enumerable.Repeat(import(material), Math.Max(1, info.Slots.Length)).ToArray();
        var list = material.Split('|');
        return info.Slots.Select((_, i) => SlotMaterial(list, i) is { } p ? import(p) : 0).ToArray();
    }
}
