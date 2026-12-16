// uGUI's event system with the bridge's pointer in it. uGUI's input modules (StandaloneInputModule and any other
// BaseInputModule) read the mouse through a BaseInput, which reads UnityEngine.Input: the operating system's own
// cursor and buttons. The IL post-processor leaves Unity's assemblies as they are, so that read is never routed through
// LegacyInput, and during a run the event system would answer for wherever the person's mouse rests: hovering,
// clicking and EventSystem.IsPointerOverGameObject() all from the real cursor, and the bridge's pointer clicks never
// reaching a uGUI control.
//
// While a run plays (Hands.Tick: LegacyInput.Isolated), every input module on the current EventSystem takes
// AutopilotUiInput as its inputOverride: the mouse's position, buttons and wheel, and the Submit, Cancel and
// navigation axes, from LegacyInput (the bridge's alone in a run), no touches. The EventSystem is kept focused, as the
// Input System's run settings ignore focus, so the bridge's input reaches the UI whatever window has focus. When the
// run ends (or play mode does) each module gets back the override it had, so a person's own play outside runs is
// untouched.
//
// The Input System's InputSystemUIInputModule reads its own actions, not BaseInput: during a run the person's devices
// are disabled and the bridge's mouse sits at the pointer (Hands.IsolateDevices), so it already reads the bridge's.

using System.Collections.Generic;
using UnityEngine;
#if AUTOPILOT_UGUI
using UnityEngine.EventSystems;
#endif

namespace Autopilot.Playtest
{
#if AUTOPILOT_UGUI
    /// <summary>A uGUI input module's input during a run: the bridge's (LegacyInput), not the operating system's.</summary>
    [AddComponentMenu("")]
    public sealed class AutopilotUiInput : BaseInput
    {
        public override string compositionString => "";
        public override bool mousePresent => true;
        public override bool GetMouseButtonDown(int button) => LegacyInput.GetMouseButtonDown(button);
        public override bool GetMouseButtonUp(int button) => LegacyInput.GetMouseButtonUp(button);
        public override bool GetMouseButton(int button) => LegacyInput.GetMouseButton(button);
        public override Vector2 mousePosition => LegacyInput.mousePosition;
        public override Vector2 mouseScrollDelta => LegacyInput.mouseScrollDelta;
        public override bool touchSupported => false;
        public override int touchCount => 0;
        public override Touch GetTouch(int index) => default;
        public override float GetAxisRaw(string axisName) => LegacyInput.GetAxisRaw(axisName);
        public override bool GetButtonDown(string buttonName) => LegacyInput.GetButtonDown(buttonName);
    }
#endif

    /// <summary>Puts AutopilotUiInput on uGUI's input modules while a run plays and puts back what they had after.</summary>
    public static class UiInput
    {
#if AUTOPILOT_UGUI
        static readonly Dictionary<BaseInputModule, BaseInput> before = new Dictionary<BaseInputModule, BaseInput>();
        static readonly List<AutopilotUiInput> added = new List<AutopilotUiInput>();
        static readonly List<BaseInputModule> modules = new List<BaseInputModule>();
        static bool on, focused;

        /// <summary>Every frame (Hands.Tick): <paramref name="run"/> is whether a run plays, so the UI reads the bridge.</summary>
        public static void Tick(bool run)
        {
            if (run)
            {
                var current = EventSystem.current;
                if (current != null) Install(current);
            }
            else if (on)
            {
                PutBack();
            }
        }

        /// <summary>The event system's input modules read the bridge (again: a module added, or an override the game set
        /// since, is taken too), and the event system counts as focused.</summary>
        internal static void Install(EventSystem events)
        {
            on = true;
            events.GetComponents(modules);
            foreach (var module in modules)
            {
                if (module == null || module.inputOverride is AutopilotUiInput) continue;
                before[module] = module.inputOverride;
                var mine = module.GetComponent<AutopilotUiInput>();
                if (mine == null)
                {
                    mine = module.gameObject.AddComponent<AutopilotUiInput>();
                    mine.hideFlags = HideFlags.HideInInspector;
                    added.Add(mine);
                }
                module.inputOverride = mine;
            }
            modules.Clear();
            // (StandaloneInputModule does nothing while its event system lacks the application's focus)
            if (Application.isPlaying && !events.isFocused)
            {
                events.SendMessage("OnApplicationFocus", true, SendMessageOptions.DontRequireReceiver);
                focused = true;
            }
        }

        /// <summary>Each module gets back the override it had before the run; the focus is the application's again.</summary>
        internal static void PutBack()
        {
            on = false;
            foreach (var pair in before)
                if (pair.Key != null && pair.Key.inputOverride is AutopilotUiInput)
                    pair.Key.inputOverride = pair.Value;
            before.Clear();
            foreach (var mine in added)
            {
                if (mine == null) continue;
                if (Application.isPlaying) Object.Destroy(mine);
                else Object.DestroyImmediate(mine);
            }
            added.Clear();
            if (focused)
            {
                focused = false;
                var current = EventSystem.current;
                if (current != null && Application.isPlaying && current.isFocused != Application.isFocused)
                    current.SendMessage("OnApplicationFocus", Application.isFocused, SendMessageOptions.DontRequireReceiver);
            }
        }

        /// <summary>Whether the UI reads the bridge now, for tests.</summary>
        internal static bool Installed => on;

#if UNITY_EDITOR
        // (leaving play mode in a run: nothing is left behind for the next one)
        [UnityEditor.InitializeOnLoadMethod]
        static void PutBackOnExitingPlayMode() =>
            UnityEditor.EditorApplication.playModeStateChanged += state =>
            {
                if (state == UnityEditor.PlayModeStateChange.ExitingPlayMode && on) PutBack();
            };
#endif
#else
        public static void Tick(bool run) { }
#endif
    }
}
