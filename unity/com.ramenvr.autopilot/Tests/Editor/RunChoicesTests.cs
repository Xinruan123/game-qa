// The run box's Model dropdown, as the Unreal, Godot and Roblox plugins': the account frame's run_choices read, the
// entry the box starts on, what a run sends, and the pick kept for this project only (never sent to the agent service).
// The frames are the agent service's (tests/test_run_choice.py has them).

using System.Collections.Generic;
using System.IO;
using Autopilot.Playtest.Editor;
using NUnit.Framework;
using UnityEditor;

namespace Autopilot.Playtest.Tests
{
    public class RunChoicesTests
    {
        const string AuraListFrame = "{\"type\": \"account\", \"mode\": \"aura\", \"signed_in\": true, \"run_choices\": {"
            + "\"agents\": [{\"id\": \"claude\", \"label\": \"Claude Code\", \"models\": [{\"id\": \"claude-opus-5-5\", \"label\": \"Opus 5.5\", \"own\": true}]}],"
            + "\"models\": ["
            + "{\"id\": \"claude-opus-5-5\", \"label\": \"Opus 5.5\", \"agents\": [\"claude\"], \"playable\": true, \"own\": true},"
            + "{\"id\": \"auto\", \"label\": \"Auto\", \"agents\": [\"opencode\", \"claude\"], \"playable\": true},"
            + "{\"id\": \"opus-5.5\", \"label\": \"Claude Opus 5.5\", \"agents\": [\"claude\"], \"playable\": true, \"cost_multiplier\": 3},"
            + "{\"id\": \"gpt-6.1-sol\", \"label\": \"GPT-6.1 Sol\", \"agents\": [\"codex\"], \"playable\": true, \"cost_multiplier\": 1.5},"
            + "{\"id\": \"grok-9\", \"label\": \"Grok 9\", \"agents\": [], \"playable\": false, \"reason\": \"not available for Autopilot runs yet\"}],"
            + "\"chosen\": {\"agent\": \"claude\", \"model\": \"claude-opus-5-5\", \"own\": true}}}";
        const string AuraOneItemFrame = "{\"type\": \"account\", \"mode\": \"aura\", \"signed_in\": true, \"run_choices\": {"
            + "\"agents\": [{\"id\": \"claude\", \"label\": \"Claude Code\", \"models\": [{\"id\": \"claude-opus-5-5\", \"label\": \"Claude Opus 5.5\"}]}],"
            + "\"chosen\": {\"agent\": \"claude\", \"model\": \"claude-opus-5-5\"}}}";
        const string OwnKeysFrame = "{\"type\": \"account\", \"mode\": \"own_keys\", \"run_choices\": {\"agents\": ["
            + "{\"id\": \"opencode\", \"label\": \"OpenCode\", \"models\": [{\"id\": \"claude-opus-5-5\", \"label\": \"Claude Opus 5.5\"}]},"
            + "{\"id\": \"claude\", \"label\": \"Claude Code\", \"models\": [{\"id\": \"claude-opus-5-5\", \"label\": \"Claude Opus 5.5\"}]}],"
            + "\"chosen\": {\"agent\": \"claude\", \"model\": \"claude-opus-5-5\"}}}";

        string settingsFile;

        // (the settings a pick saves go to a temporary file, never this project's UserSettings)
        [SetUp]
        public void UseATemporarySettingsFile()
        {
            settingsFile = Path.Combine(Path.GetTempPath(), "autopilot-runchoices-" + System.Guid.NewGuid().ToString("N") + ".json");
            PlaytestSettings.PathForTests = settingsFile;
            AutopilotView.ForgetRunPicksHere();
        }

        [TearDown]
        public void PutTheSettingsFileBack()
        {
            PlaytestSettings.PathForTests = null;
            AutopilotView.ForgetRunPicksHere();
            if (File.Exists(settingsFile)) File.Delete(settingsFile);
        }

        static AccountInfo Account(string json) => AccountInfo.From(Json.ParseObject(json));
        static RunPick Pick(string agent, string model, bool own = false) => new RunPick { Agent = agent, Model = model, Own = own };

        [Test]
        public void TheFramesRunChoicesAreRead()
        {
            Assert.IsFalse(Account("{\"type\": \"account\", \"mode\": \"own_keys\"}").RunChoices.Offered, "an older agent service: no dropdown");
            var aura = Account(AuraListFrame).RunChoices;
            Assert.IsTrue(aura.Offered && aura.AuraList && !aura.CommandLine);
            Assert.AreEqual(5, aura.Items.Count);
            Assert.IsTrue(aura.Items[0].Own && aura.Items[0].Label == "Opus 5.5", "own first");
            Assert.AreEqual("opencode", aura.Items[1].Agent, "Auto sent with its first agent");
            Assert.AreEqual(2, aura.Items[1].Agents.Count);
            Assert.IsFalse(aura.Items[2].Own, "Aura's entries aren't own");
            Assert.IsFalse(aura.Items[4].Playable);
            Assert.AreEqual("Grok 9 (not available for Autopilot runs yet)", aura.Items[4].Words, "greyed, with why");
            Assert.IsTrue(aura.Chosen.Own);
            var one = Account(AuraOneItemFrame).RunChoices;
            Assert.IsTrue(!one.AuraList && one.Items.Count == 1 && one.Items[0].Own && one.Chosen.Own, "through Aura with no list: own");
            var own = Account(OwnKeysFrame).RunChoices;
            Assert.AreEqual("Claude Opus 5.5 · OpenCode", own.Items[0].Label, "labelled with the agent when more than one");
            Assert.IsFalse(own.Items[0].Own || own.Chosen.Own);
            Assert.IsTrue(Account("{\"type\": \"account\", \"mode\": \"own_keys\", \"run_choices\": {\"agents\": [], \"chosen\": null, \"command_line\": true}}").RunChoices.CommandLine);
            var many = "{\"type\": \"account\", \"mode\": \"aura\", \"run_choices\": {\"agents\": [], \"models\": [{\"label\": \"no id\"}";
            for (var i = 0; i < RunChoices.Max + 10; i++) many += ", {\"id\": \"m" + i + "\", \"agents\": [\"claude\"], \"playable\": true}";
            var cut = Account(many + "], \"chosen\": null}}").RunChoices;
            Assert.AreEqual(RunChoices.Max, cut.Items.Count, "cut");
            Assert.AreEqual("m0", cut.Items[0].Model, "no id: skipped");
            Assert.IsNull(cut.Chosen);
        }

        [Test]
        public void TheBoxStartsOnTheRunBoxsPickThenTheModelFlagThenThisProjectsPick()
        {
            var aura = Account(AuraListFrame).RunChoices;
            Assert.AreEqual(0, aura.Start(null, false, out var missing));
            Assert.IsFalse(missing);
            Assert.AreEqual(2, aura.Start(Pick("claude", "opus-5.5"), false, out _), "this project's pick");
            Assert.AreEqual(1, aura.Start(Pick("claude", "auto"), false, out _), "Auto by any of its agents");
            Assert.AreEqual(-1, aura.Find(Pick("claude", "claude-opus-5-5", false)), "own and Aura's with one id told apart");
            Assert.AreEqual(0, aura.Start(Pick("opencode", "grok-9"), false, out missing));
            Assert.IsTrue(missing, "a greyed one is never started on");
            Assert.AreEqual(0, aura.Start(Pick("opencode", "gone-model"), false, out missing));
            Assert.IsTrue(missing, "not listed now");
            var one = Account(AuraOneItemFrame).RunChoices;
            Assert.AreEqual(0, one.Start(Pick("claude", "opus-5.5"), false, out missing));
            Assert.IsTrue(missing, "before the list");
            Assert.AreEqual(0, aura.Start(RunPick.Of(one.Items[0]), false, out missing));
            Assert.IsFalse(missing, "own kept before the list is own with it");
            Assert.AreEqual(0, aura.Start(Pick("claude", "an-older-own-id", true), false, out missing));
            Assert.IsFalse(missing, "own kept, another id now");
            Assert.AreEqual(0, one.Start(Pick("claude", "claude-opus-5-5", false), false, out missing));
            Assert.IsTrue(missing, "an Aura key with own's id kept, no list: missing");
            aura.CommandLine = true;
            Assert.AreEqual(0, aura.Start(Pick("claude", "opus-5.5"), false, out missing));
            Assert.IsFalse(missing, "--model over this project's pick");
            Assert.AreEqual(2, aura.Start(Pick("claude", "opus-5.5"), true, out _), "the run box's pick over --model");
            var own = Account(OwnKeysFrame).RunChoices;
            Assert.AreEqual(1, own.Start(null, false, out _));
            Assert.AreEqual(0, own.Start(Pick("opencode", "claude-opus-5-5"), false, out _), "the agent counts");
            Assert.AreEqual(1, own.Start(Pick("codex", "gpt-6.1-sol"), false, out missing));
            Assert.IsTrue(missing);
            Assert.AreEqual(-1, new RunChoices { Offered = true }.Start(null, false, out _), "nothing to pick");
        }

        [Test]
        public void ARunSendsTheEntryShown()
        {
            var aura = Account(AuraListFrame).RunChoices;
            var run = new Dictionary<string, object>();
            aura.AddTo(run, aura.Items[2]);
            Assert.AreEqual("claude", run["agent"]);
            Assert.AreEqual("opus-5.5", run["model"], "Aura's key");
            Assert.AreEqual(false, run["own"], "own sent with Aura's list");
            var own = Account(OwnKeysFrame).RunChoices;
            run = new Dictionary<string, object>();
            own.AddTo(run, own.Items[0]);
            Assert.IsFalse(run.ContainsKey("own"), "own keys: no own field");
            var one = Account(AuraOneItemFrame).RunChoices;
            run = new Dictionary<string, object>();
            one.AddTo(run, one.Items[0]);
            Assert.AreEqual(true, run["own"], "no list: own sent");
        }

        [Test]
        public void APickIsKeptForThisProjectOnlyAndRunSaysWhenItIsntOffered()
        {
            var s = new PlaytestSettings();
            AutopilotView.ForgetRunPicksHere();
            Assert.IsNull(AutopilotView.ShownRunModel(Account("{\"type\": \"account\", \"mode\": \"own_keys\"}"), s, out _), "none offered: no dropdown");
            var frame = new Dictionary<string, object> { ["kind"] = "auto" };
            Assert.AreEqual("", AutopilotView.AddRunModel(frame, Account("{\"type\": \"account\", \"mode\": \"own_keys\"}"), s));
            Assert.IsFalse(frame.ContainsKey("agent"), "none offered: the frame as before");
            var aura = Account(AuraListFrame);
            Assert.AreEqual("Grok 9: not available for Autopilot runs yet", AutopilotView.PickRunModel(aura, s, aura.RunChoices.Items[4]));
            Assert.IsNull(s.RunPickAura, "a greyed one isn't kept");
            var path = PlaytestSettings.FilePath;
            Assert.AreEqual(settingsFile, path, "a temporary file, not this project's UserSettings");
            {
                Assert.AreEqual("", AutopilotView.PickRunModel(aura, s, aura.RunChoices.Items[2]));
                Assert.AreEqual("opus-5.5", s.RunPickAura.Model);
                Assert.IsNull(s.RunPickOwnKeys, "Aura's slot only");
                var back = PlaytestSettings.Load(path);
                Assert.AreEqual("opus-5.5", back.RunPickAura.Model, "saved in this project's UserSettings");
                Assert.IsFalse(back.RunPickAura.Own);
                Assert.AreEqual("opus-5.5", AutopilotView.ShownRunModel(aura, s, out _).Model);
                // before Aura's list: own shown, the pick kept, Run says so
                frame = new Dictionary<string, object> { ["kind"] = "auto" };
                var said = AutopilotView.AddRunModel(frame, Account(AuraOneItemFrame), s);
                Assert.AreEqual("This project's model opus-5.5 isn't offered now: this run plays Claude Opus 5.5", said);
                Assert.AreEqual(true, frame["own"]);
                // --model over this project's pick until a pick is made here
                AutopilotView.ForgetRunPicksHere();
                var flagged = Account(AuraListFrame.Replace("\"chosen\": {", "\"command_line\": true, \"chosen\": {"));
                Assert.AreEqual(0, flagged.RunChoices.Items.IndexOf(AutopilotView.ShownRunModel(flagged, s, out _)));
                AutopilotView.PickRunModel(flagged, s, flagged.RunChoices.Items[2]);
                Assert.AreEqual(2, flagged.RunChoices.Items.IndexOf(AutopilotView.ShownRunModel(flagged, s, out _)));
            }
        }

        [Test]
        public void APickMadeHereOutlivesADomainReload()
        {
            // Every run enters Play mode, which reloads the scripts: the pick made in the box is kept in SessionState
            // (kept for the editor session), so it still wins over serve's --model after the run
            var s = new PlaytestSettings();
            var flagged = Account(AuraListFrame.Replace("\"chosen\": {", "\"command_line\": true, \"chosen\": {"));
            AutopilotView.PickRunModel(flagged, s, flagged.RunChoices.Items[2]);
            Assert.IsTrue(SessionState.GetBool(AutopilotView.PickedHereKey + "aura", false), "kept across a domain reload");
            Assert.IsFalse(SessionState.GetBool(AutopilotView.PickedHereKey + "own_keys", false), "Aura's way only");
            Assert.AreEqual(2, flagged.RunChoices.Items.IndexOf(AutopilotView.ShownRunModel(flagged, s, out _)));
        }

        [Test]
        public void AMenuPickIsKeptForTheWayRunsGoWhenItIsPicked()
        {
            // The menu was opened with own keys; an account frame came meanwhile (signed in to Aura): the pick goes to
            // Aura's slot, and only if Aura's list has it
            var s = new PlaytestSettings();
            var before = Account(OwnKeysFrame);
            var now = Account(AuraListFrame);
            Assert.AreEqual("", AutopilotView.PickFromMenu(now, s, before.RunChoices.Items[0]));
            Assert.IsNull(s.RunPickAura, "an entry the list now hasn't: nothing kept");
            Assert.IsNull(s.RunPickOwnKeys, "nothing kept in the old way's slot");
            var older = Account(AuraListFrame);
            AutopilotView.PickFromMenu(now, s, older.RunChoices.Items[3]);
            Assert.AreEqual("gpt-6.1-sol", s.RunPickAura?.Model, "the same entry in the list now: kept for the way runs go now");
            Assert.IsNull(s.RunPickOwnKeys);
        }
    }
}
