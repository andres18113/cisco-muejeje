// Compiled together with the tracked OwnedView.cs. No input or control retention.
public sealed class WorkspaceFacts {
    public string Status = "INCONCLUSIVE", Reason = "provider_error";
    public int Private, Nodes, Excluded, Actions, Shortcuts, Labels, Invokable, Matches;
    public int ActionLabels, HelpMatches, ViewMenus, Expandable;
}

public static class Workspace {
    // Root, structural panes and toolbar/menu ancestry only. Never walk content controls.
    internal static bool Classify(WorkspaceFacts f, int pid, int depth, bool scope,
                                  Func<AutomationProperty,object> read) {
        if (++f.Nodes > 192 || depth > 9) throw new InvalidOperationException("limit");
        if (!pid.Equals(read(AutomationElement.ProcessIdProperty)))
            throw new InvalidOperationException("provider_owner");
        if (!false.Equals(read(AutomationElement.IsPasswordProperty))) {
            ++f.Private;
            ++f.Excluded;
            return false;
        }
        object t = read(AutomationElement.ControlTypeProperty);
        if (t == ControlType.MenuBar || t == ControlType.Menu || t == ControlType.ToolBar ||
            t == ControlType.Pane || t == ControlType.Group || depth == 0 && t == ControlType.Window)
            return true;
        if (!scope || t != ControlType.MenuItem && t != ControlType.Button && t != ControlType.SplitButton) {
            ++f.Excluded;
            return false;
        }
        if (!true.Equals(read(AutomationElement.IsEnabledProperty))) {
            ++f.Excluded;
            return false;
        }
        ++f.Actions;
        bool hotkey = "Shift+W".Equals(read(AutomationElement.AcceleratorKeyProperty));
        object name = read(AutomationElement.NameProperty);
        bool action = "Show Workspace List".Equals(name);
        bool label = action || "Workspace List".Equals(name);
        bool help = "View the workspace as a tabular list of devices and links."
            .Equals(read(AutomationElement.HelpTextProperty));
        if (action) ++f.ActionLabels;
        if (help) ++f.HelpMatches;
        if (t == ControlType.MenuItem && ("View".Equals(name) || "&View".Equals(name))) {
            ++f.ViewMenus;
            if (true.Equals(read(AutomationElement.IsExpandCollapsePatternAvailableProperty)) &&
                false.Equals(read(AutomationElement.IsOffscreenProperty))) ++f.Expandable;
        }
        if (label) {
            ++f.Labels;
            if (true.Equals(read(AutomationElement.IsInvokePatternAvailableProperty)) &&
                false.Equals(read(AutomationElement.IsOffscreenProperty))) ++f.Invokable;
        }
        if (hotkey) ++f.Shortcuts;
        if (label || hotkey || help) ++f.Matches;
        return t == ControlType.MenuItem;
    }

}
