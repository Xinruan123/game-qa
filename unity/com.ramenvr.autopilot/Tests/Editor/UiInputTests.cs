#if AUTOPILOT_UGUI
using NUnit.Framework;
using UnityEngine;
using UnityEngine.EventSystems;

namespace Autopilot.Playtest.Tests
{
    /// <summary>
    /// During a run uGUI's input modules read the bridge's pointer and buttons (UiInput, AutopilotUiInput), not the
    /// operating system's cursor, and get back the input they had when it ends.
    /// </summary>
    public class UiInputTests
    {
        GameObject host;

        [SetUp]
        public void SetUp()
        {
            host = new GameObject("EventSystem", typeof(EventSystem), typeof(StandaloneInputModule));
            LegacyInput.Clear();
        }

        [TearDown]
        public void TearDown()
        {
            UiInput.PutBack();
            LegacyInput.Active = false;
            LegacyInput.Isolated = false;
            LegacyInput.Clear();
            Object.DestroyImmediate(host);
        }

        [Test]
        public void ARunsInputModulesReadTheBridgesPointerAndButtons()
        {
            var module = host.GetComponent<StandaloneInputModule>();
            LegacyInput.Active = true;
            LegacyInput.Isolated = true;

            UiInput.Install(host.GetComponent<EventSystem>());
            Assert.That(UiInput.Installed, Is.True);
            Assert.That(module.inputOverride, Is.InstanceOf<AutopilotUiInput>());
            Assert.That(module.input, Is.SameAs(module.inputOverride));

            LegacyInput.Pointer(new Vector2(123, 45));
            Assert.That(module.input.mousePosition, Is.EqualTo(new Vector2(123, 45)));
            Assert.That(module.input.mousePresent, Is.True);
            Assert.That(module.input.touchCount, Is.EqualTo(0));
            Assert.That(module.input.GetMouseButton(0), Is.False);
            LegacyInput.Key(KeyCode.Mouse0, true);
            Assert.That(module.input.GetMouseButton(0), Is.True);
            Assert.That(module.input.GetMouseButtonDown(0), Is.True);
            LegacyInput.Key(KeyCode.Mouse0, false);
            Assert.That(module.input.GetMouseButton(0), Is.False);
        }

        [Test]
        public void TheGamesOwnInputIsPutBackAfterTheRun()
        {
            var module = host.GetComponent<StandaloneInputModule>();
            var games = host.AddComponent<BaseInput>();
            module.inputOverride = games;

            UiInput.Install(host.GetComponent<EventSystem>());
            UiInput.Install(host.GetComponent<EventSystem>());  // (the next frame: nothing changes)
            Assert.That(module.inputOverride, Is.InstanceOf<AutopilotUiInput>());
            Assert.That(host.GetComponents<AutopilotUiInput>().Length, Is.EqualTo(1));

            UiInput.Tick(false);
            Assert.That(UiInput.Installed, Is.False);
            Assert.That(module.inputOverride, Is.SameAs(games));
            Assert.That(host.GetComponent<AutopilotUiInput>(), Is.Null);
        }

        [Test]
        public void AModuleWithNoOverrideGoesBackToItsOwnInput()
        {
            var module = host.GetComponent<StandaloneInputModule>();
            UiInput.Install(host.GetComponent<EventSystem>());
            UiInput.Tick(false);
            Assert.That(module.inputOverride, Is.Null);
            Assert.That(module.input, Is.Not.InstanceOf<AutopilotUiInput>());
        }
    }
}
#endif
