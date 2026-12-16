using System;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace GameQa
{
    /// <summary>
    /// 带 -qaUrl / -qaScene 启动的编辑器只用来跑测试：只要停在编辑模式就打开场景进 Play。
    /// 所以工具让 Play 停下，就等于重新开一局。没有 -qaUrl 时什么都不做。
    /// </summary>
    [InitializeOnLoad]
    internal static class Boot
    {
        // Autopilot 插件跨域重载保存连接用的键（EditorHost.StateKey）；插件升级后要核对
        private const string PluginStateKey = "AutopilotPlaytest.Client";
        private const string ConnectedKey = "GameQa.Connected";
        private static readonly string Url = Arg("-qaUrl");
        private static readonly string Scene = Arg("-qaScene");
        private static double _next;

        static Boot()
        {
            if (Url != null) EditorApplication.update += Tick;
        }

        private static void Tick()
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isCompiling || EditorApplication.isUpdating) return;
            double now = EditorApplication.timeSinceStartup;
            if (_next <= 0) _next = now + 3;   // 刚加载完，等各包的初始化跑完
            if (now < _next) return;
            _next = now + 5;
            if (Scene != null) EditorSceneManager.OpenScene(Scene, OpenSceneMode.Single);
            if (!SessionState.GetBool(ConnectedKey, false))
            {
                SessionState.SetBool(ConnectedKey, true);
                SessionState.SetString(PluginStateKey, "{\"url\":\"" + Url + "\",\"token\":\"\",\"want\":true,\"session\":\"\"," +
                                                       "\"run_active\":false,\"sent_run\":true,\"exit_when_done\":false}");
            }
            Debug.Log("[GameQA] 进入 Play：" + Scene);
            EditorApplication.EnterPlaymode();
        }

        private static string Arg(string name)
        {
            string[] args = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(args, name);
            return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
        }
    }
}
