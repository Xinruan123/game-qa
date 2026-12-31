using System;
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace GameQa
{
    [InitializeOnLoad]
    internal static class InPlaceBoot
    {
        const string Folder = "Library/GameQaSession/";
        const string Request = Folder + "request";
        const string Key = "GameQa.Active";
        static double next;
        static readonly Type Host = Type.GetType("Autopilot.Playtest.Editor.EditorHost, Autopilot.Playtest.Editor");

        static InPlaceBoot() => EditorApplication.update += Tick;

        [MenuItem("Tools/Game QA/Install Autopilot")]
        static void InstallAutopilot()
        {
            UnityEditor.PackageManager.Client.Add("https://github.com/ramenvr/autopilot.git?path=/plugin/unity/com.ramenvr.autopilot#60ddaaf5b39110bb87ea1b580b201b9d25f9742e");
        }

        [MenuItem("Tools/Game QA/Install Autopilot", true)]
        static bool NeedsAutopilot() => Host == null;

        static void Tick()
        {
            double now = EditorApplication.timeSinceStartup;
            if (now < next || EditorApplication.isCompiling || EditorApplication.isUpdating) return;
            next = now + 0.25;
            string active = SessionState.GetString(Key, "");
            if (active == "" && !File.Exists(Request)) return;
            string[] args = File.Exists(Request) ? File.ReadAllLines(Request) : Array.Empty<string>();
            bool valid = args.Length == 4 && Guid.TryParseExact(args[0], "N", out _) &&
                         args[1].StartsWith("ws://127.0.0.1:") && int.TryParse(args[3], out int pid) && Alive(pid);
            if (active != "" && (!valid || active != args[0]))
            {
                if (SessionState.GetBool(Key + ".play", false) && EditorApplication.isPlayingOrWillChangePlaymode)
                {
                    EditorApplication.ExitPlaymode();
                    return;
                }
                if (SessionState.GetBool(Key + ".play", false))
                {
                    Host.GetMethod("Disconnect", new[] { typeof(bool) }).Invoke(null, new object[] { false });
                    string previous = SessionState.GetString(Key + ".previous", "");
                    EditorSceneManager.playModeStartScene = previous == "" ? null : AssetDatabase.LoadAssetAtPath<SceneAsset>(previous);
                }
                SessionState.EraseString(Key);
                SessionState.EraseBool(Key + ".play");
                SessionState.EraseString("GameQa.Scene");
                File.Delete(Folder + active + ".busy");
                return;
            }
            if (!valid || File.Exists(Folder + args[0] + ".error") || SessionState.GetBool(Key + ".play", false)) return;
            try
            {
                if (EditorApplication.isPlayingOrWillChangePlaymode) throw new Exception("编辑器正在手动 Play，未接管");
                if (active == "")
                {
                    File.WriteAllText(Folder + args[0] + ".busy", "");
                    SessionState.SetString(Key, args[0]);
                    next = now + 1;
                    AssetDatabase.Refresh();
                    return;
                }
                if (EditorUtility.scriptCompilationFailed) throw new Exception("原工程编译失败");
                var scene = AssetDatabase.LoadAssetAtPath<SceneAsset>(args[2]);
                if (!scene || Host == null) throw new Exception("找不到测试场景或 Autopilot");
                var client = Host.GetMethod("Ensure").Invoke(null, null);
                var type = client.GetType();
                if ((bool)type.GetProperty("Connected").GetValue(client)) throw new Exception("Autopilot 已被其他连接占用");
                SessionState.SetString(Key + ".previous", AssetDatabase.GetAssetPath(EditorSceneManager.playModeStartScene));
                SessionState.SetString("GameQa.Scene", args[2]);
                SessionState.SetBool(Key + ".play", true);
                EditorSceneManager.playModeStartScene = scene;
                type.GetMethod("Connect").Invoke(client, new object[] { args[1], "", false });
                EditorApplication.EnterPlaymode();
            }
            catch (Exception e) { File.WriteAllText(Folder + args[0] + ".error", e.ToString()); }
        }

        static bool Alive(int pid)
        {
            try { using (var process = System.Diagnostics.Process.GetProcessById(pid)) return !process.HasExited; }
            catch (ArgumentException) { return false; }
        }
    }
}
