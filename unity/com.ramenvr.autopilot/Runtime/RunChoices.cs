// The run box's Model dropdown, as the Unreal, Godot and Roblox plugins read it: the account frame's run_choices
// (autopilot/run_choice.py), the entry the box starts on, and what a run sends.

using System.Collections.Generic;

namespace Autopilot.Playtest
{
    /// <summary>One entry of the Model dropdown: the agent it is sent with (the first that plays it here), the agents
    /// that play it, the model (Aura's key through Aura's list), its label, whether it is Autopilot's own, whether it
    /// can be picked here and why not.</summary>
    public sealed class RunModel
    {
        public string Agent = "";
        public List<string> Agents = new List<string>();
        public string Model = "";
        public string Label = "";
        public bool Own;
        public bool Playable;
        public string Reason = "";

        /// <summary>Its words in the list: a greyed one with why.</summary>
        public string Words => Playable || Reason.Length == 0 ? Label : Label + " (" + Reason + ")";
    }

    /// <summary>A pick kept for this project: an agent, a model and whether it is Autopilot's own.</summary>
    public sealed class RunPick
    {
        public string Agent = "";
        public string Model = "";
        public bool Own;

        public static RunPick Of(RunModel item) => new RunPick { Agent = item.Agent, Model = item.Model, Own = item.Own };

        /// <summary>A pick as saved ({agent, model, own}) read back; null when there is none or it isn't one.</summary>
        public static RunPick Read(Dictionary<string, object> o)
        {
            var agent = Json.Str(o, "agent", "");
            var model = Json.Str(o, "model", "");
            if (o == null || agent.Length == 0 || model.Length == 0) return null;
            return new RunPick { Agent = agent, Model = model, Own = o.TryGetValue("own", out var v) && v is bool b && b };
        }

        public Dictionary<string, object> ToJson() => new Dictionary<string, object> { ["agent"] = Agent, ["model"] = Model, ["own"] = Own };
    }

    /// <summary>The account frame's run_choices as the dropdown uses them. Not offered (no dropdown) without them: an
    /// older agent service, or Aura's own plugin's connection.</summary>
    public sealed class RunChoices
    {
        /// <summary>The most entries kept from one frame.</summary>
        public const int Max = 250;

        public bool Offered;
        /// <summary>Aura's list (its entries in its order, Autopilot's own first), not each agent's models.</summary>
        public bool AuraList;
        /// <summary>serve's --model set where the box starts: it wins over this project's pick.</summary>
        public bool CommandLine;
        public List<RunModel> Items = new List<RunModel>();
        /// <summary>The agent service's choice (null: none).</summary>
        public RunPick Chosen;

        /// <summary>The frame's run_choices (<paramref name="m"/>: the account frame). With Aura's list: its entries;
        /// else each agent's models ("&lt;model&gt; · &lt;agent&gt;" when more than one agent is offered). Through Aura
        /// with no list, the one item is Autopilot's own (its pair asks Aura for no model).</summary>
        public static RunChoices Read(Dictionary<string, object> m)
        {
            var c = new RunChoices();
            var rc = Json.Obj(m, "run_choices");
            if (rc == null) return c;
            c.Offered = true;
            c.CommandLine = rc.TryGetValue("command_line", out var cl) && cl is bool clb && clb;
            var models = Json.List(rc, "models");
            c.AuraList = models != null;
            if (models != null)
            {
                foreach (var e in models)
                {
                    if (!(e is Dictionary<string, object> o) || Json.Str(o, "id", "").Length == 0 || c.Items.Count >= Max) continue;
                    var item = new RunModel { Model = Json.Str(o, "id", ""), Label = Json.Str(o, "label", ""), Own = True(o, "own"),
                        Reason = Json.Str(o, "reason", "") };
                    foreach (var a in Json.List(o, "agents") ?? new List<object>())
                        if (a is string s && s.Length > 0) item.Agents.Add(s);
                    item.Agent = item.Agents.Count > 0 ? item.Agents[0] : "";
                    item.Playable = True(o, "playable") && item.Agents.Count > 0;
                    if (item.Label.Length == 0) item.Label = item.Model;
                    c.Items.Add(item);
                }
            }
            else
            {
                var agents = new List<Dictionary<string, object>>();
                foreach (var a in Json.List(rc, "agents") ?? new List<object>())
                    if (a is Dictionary<string, object> ao) agents.Add(ao);
                foreach (var a in agents)
                {
                    var id = Json.Str(a, "id", "");
                    if (id.Length == 0) continue;
                    foreach (var mo in Json.List(a, "models") ?? new List<object>())
                    {
                        if (!(mo is Dictionary<string, object> o) || Json.Str(o, "id", "").Length == 0 || c.Items.Count >= Max) continue;
                        var label = Json.Str(o, "label", "");
                        if (label.Length == 0) label = Json.Str(o, "id", "");
                        if (agents.Count > 1)
                        {
                            var al = Json.Str(a, "label", "");
                            label += " · " + (al.Length > 0 ? al : id);
                        }
                        c.Items.Add(new RunModel { Agent = id, Agents = new List<string> { id }, Model = Json.Str(o, "id", ""), Label = label,
                            Own = True(o, "own"), Playable = true });
                    }
                }
            }
            var chosen = Json.Obj(rc, "chosen");
            if (chosen != null)
                c.Chosen = new RunPick { Agent = Json.Str(chosen, "agent", ""), Model = Json.Str(chosen, "model", ""), Own = True(chosen, "own") };
            if (Json.Str(m, "mode", "") == AccountInfo.ModeAura && !c.AuraList)
            {
                foreach (var item in c.Items) item.Own = true;
                if (c.Chosen != null) c.Chosen.Own = true;
            }
            return c;
        }

        static bool True(Dictionary<string, object> o, string key) => o.TryGetValue(key, out var v) && v is bool b && b;

        /// <summary>The entry a pick is (-1: none). Autopilot's own kept is the own entry whatever its id now (as the
        /// agent service reads it); the own entry and one of Aura's may share an id: the own flag tells them apart.</summary>
        public int Find(RunPick pick)
        {
            if (pick == null) return -1;
            for (var i = 0; i < Items.Count; i++)
            {
                var item = Items[i];
                var same = (item.Own && pick.Own) || (item.Model == pick.Model && item.Own == pick.Own);
                if (item.Playable && item.Agents.Contains(pick.Agent) && same) return i;
            }
            return -1;
        }

        /// <summary>The entry the box shows (-1: none, no dropdown): a pick made in this run box
        /// (<paramref name="pickedHere"/>) or this project's pick, unless serve's --model set where the box starts;
        /// else the agent service's choice; else the first that can be picked. <paramref name="missing"/>: this
        /// project's pick isn't offered now (Run says so).</summary>
        public int Start(RunPick project, bool pickedHere, out bool missing)
        {
            missing = false;
            if (project != null && (pickedHere || !CommandLine))
            {
                var found = Find(project);
                if (found != -1) return found;
                missing = true;
            }
            var at = Find(Chosen);
            if (at != -1) return at;
            return Items.FindIndex(i => i.Playable);
        }

        /// <summary>The start frame's run with <paramref name="item"/>: its agent and model (Aura's key), and own with
        /// Aura's list or for the own entry (the agent service then asks Aura for no model).</summary>
        public void AddTo(Dictionary<string, object> run, RunModel item)
        {
            run["agent"] = item.Agent;
            run["model"] = item.Model;
            if (AuraList || item.Own) run["own"] = item.Own;
        }
    }
}
