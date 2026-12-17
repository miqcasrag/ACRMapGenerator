using System.Numerics;
using System.Text.Json.Nodes;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (spec ServicePark): the IR's objects (its trees, grass, buildings) settled on the service park's ground.
/// The park's pad is levelled and the ground blended back over ServicePark's BlendM around it (ServicePark.FlattenGround,
/// the collision likewise), after the IR placed its objects on the ground as it was: they floated over the cut and sank
/// in the fill (Perafort SS1, its trees out to 240 m: a wood across the park). Now an object whose origin stands within
/// KeepM of the pad's box is left out (the park's own tents, buildings and cars stand there), and one in the blend is
/// moved up or down as the ground under it (ServicePark.Pad.Height). The colliders (ObjectColliders) and the visuals
/// (VisualObjects) read the IR's instances through Settle, and the by-reference check (GameMeshInstances.Check) expects
/// what it gives, from the pad the build report keeps (by_reference.service_park_pad). Without a park nothing changes.
internal static class ServiceParkObjects
{
    /// m beyond the pad's box where no object of the IR stands
    const double KeepM = 5;

    /// This build's service park pad, set once its plan is made (StageBuild); null: the objects as the IR places them.
    public static ServicePark.Pad? Pad { get; set; }

    /// The visuals' count: instances left out on the pad, moved in the blend, and the largest move (m).
    public static int Dropped, Moved;
    public static double MaxShift;

    /// An IR instance's transform (IR metres, y up) on the park's ground: false when its origin stands on the pad (left
    /// out), else moved up or down as the ground under it. count: add it to the visuals' count.
    public static bool Settle(ServicePark.Pad? pad, ref Matrix4x4 m, Func<Vector3, V3> toUe, bool count = false)
    {
        if (pad is null) return true;
        var u = toUe(new Vector3(m.M41, m.M42, m.M43));
        double x = u.X / 100, y = u.Y / 100, z = u.Z / 100;
        if (pad.Dist(x, y) <= KeepM)
        {
            if (count) Dropped++;
            return false;
        }
        double dz = pad.Height(x, y, z) - z;
        if (dz == 0) return true;
        m.M42 += (float)dz;   // IR y up is UE z (StageBuild.Placement)
        if (count) { Moved++; MaxShift = Math.Max(MaxShift, Math.Abs(dz)); }
        return true;
    }

    public static JsonArray ToJson(ServicePark.Pad p) => [p.Yaw, p.Tx, p.Ty, p.Z, p.X0, p.X1, p.Y0, p.Y1];

    public static ServicePark.Pad? FromJson(JsonNode? n) =>
        n is JsonArray { Count: 8 } a && a.Select(v => v!.GetValue<double>()).ToArray() is var d
            ? new ServicePark.Pad(d[0], d[1], d[2], d[3], d[4], d[5], d[6], d[7])
            : null;

    /// The by-reference report's entry (the check's pad) and the count, for Visuals.IrObjects.
    public static void Report(JsonObject objRep)
    {
        if (Pad is not { } p) return;
        objRep["service_park"] = $"{Dropped} instances left out on the pad, {Moved} moved with the ground around it (up to {MaxShift:0.##} m)";
        if (objRep["by_reference"] is JsonObject b) b["service_park_pad"] = ToJson(p);
        Console.WriteLine($"service park: objects {objRep["service_park"]}");
    }
}
