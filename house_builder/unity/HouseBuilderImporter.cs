// Sets up houses from the House Builder add-on for Blender when Unity imports them.
// Keep this file in a folder named Editor. Delete it to go back to Unity's own import.
#if UNITY_EDITOR
using System.IO;
using System.Text;
using UnityEditor;
using UnityEngine;

public class HouseBuilderImporter : AssetPostprocessor
{
    const string Prefix = "homebuilder_";
    const string Collision = "_Collision";
    const string DoorLeaf = "_Leaf";
    const string Openings = "_DoorsAndWindows";
    const long LargestFile = 64 * 1024 * 1024;

    public override uint GetVersion()
    {
        return 1;
    }

    // Uses the project's own materials where they have the same name.
    void OnPreprocessModel()
    {
        if (!assetPath.EndsWith(".fbx", System.StringComparison.OrdinalIgnoreCase)
            || new FileInfo(assetPath).Length > LargestFile)
            return;
        string content = Encoding.ASCII.GetString(File.ReadAllBytes(assetPath));
        if (!content.Contains(Prefix))
            return;
        var importer = (ModelImporter)assetImporter;
        foreach (string guid in AssetDatabase.FindAssets("homebuilder t:Material"))
        {
            string path = AssetDatabase.GUIDToAssetPath(guid);
            string name = Path.GetFileNameWithoutExtension(path);
            // In the file, a zero byte ends the name. Without it, Wall_1 would also match Wall_10.
            if (!path.EndsWith(".mat") || !name.StartsWith(Prefix) || !content.Contains(name + "\0"))
                continue;
            var material = AssetDatabase.LoadAssetAtPath<Material>(path);
            if (material != null)
                importer.AddRemap(new AssetImporter.SourceAssetIdentifier(typeof(Material), name), material);
        }
    }

    void OnPostprocessModel(GameObject root)
    {
        Transform collision = null;
        foreach (Transform child in root.transform)
            if (child.name.EndsWith(Collision) && child.GetComponent<MeshFilter>() != null)
                collision = child;
        if (collision == null)
            return;
        AddCollider(collision.gameObject);
        foreach (Transform part in root.GetComponentsInChildren<Transform>(true))
        {
            if (part.name.Contains(DoorLeaf))
                continue; // Doors can move.
            StaticEditorFlags flags = StaticEditorFlags.ContributeGI | StaticEditorFlags.BatchingStatic
                | StaticEditorFlags.OccludeeStatic | StaticEditorFlags.ReflectionProbeStatic;
            bool opening = part.parent != null && part.parent.name.EndsWith(Openings);
            if (!opening)
                flags |= StaticEditorFlags.OccluderStatic; // You can see through windows.
            GameObjectUtility.SetStaticEditorFlags(part.gameObject, part == collision ? 0 : flags);
        }
    }

    static void AddCollider(GameObject target)
    {
        var filter = target.GetComponent<MeshFilter>();
        target.AddComponent<MeshCollider>().sharedMesh = filter.sharedMesh;
        Object.DestroyImmediate(target.GetComponent<MeshRenderer>());
        Object.DestroyImmediate(filter);
    }
}
#endif
