#nullable enable
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using ArchUnitNET.Domain;
using ArchUnitNET.Loader;
using static ArchUnitNET.Fluent.ArchRuleDefinition;
${framework_using}
namespace ${namespace};

/// <summary>
/// The components of ${root} and their allowed dependencies, drawn in docs/architecture.puml and checked on the
/// compiled code. .github/scripts/architecture.py checks that every namespace of the code is declared there.
/// TestsFollowComponents checks the mechanical rules of docs/design/tests.md on the tests of ${namespace}. The rules on
/// the types (no cycle in a component, few dependencies per type, the model free of the display) check the code
/// against the violations frozen in docs/architecture/frozen/, which only shrink.
/// Changing the diagram or this test is an architecture change, approved by the user.
/// </summary>
${class_attribute}public class ArchitectureTest
{
    private const string Root = "${root}";
    private const string Diagram = "docs/architecture.puml";
    private const string TestsNamespace = "${namespace}";
    private static readonly bool Writing = Environment.GetEnvironmentVariable("ARCHITECTURE_DIAGRAM") == "write";

    private static readonly Lazy<Architecture> Code = new(() => new ArchLoader()
        .LoadAssemblies(System.Reflection.Assembly.Load("${assembly}"))
        .Build());

    private static readonly Lazy<Architecture> CodeAndTests = new(() => new ArchLoader()
        .LoadAssemblies(new[] { System.Reflection.Assembly.Load("${assembly}"), typeof(ArchitectureTest).Assembly }
            .Distinct().ToArray())
        .Build());

    /// <summary>Checks nothing while WriteDiagram rewrites the arrows (ARCHITECTURE_DIAGRAM=write).</summary>
    ${test_attribute}
    public void AdheresToDiagram()
    {
        if (Writing)
        {
            return;
        }
        var violations = Types().Should().AdhereToPlantUmlDiagram(DiagramPath())
            .Evaluate(Code.Value)
            .Where(result => !result.Passed)
            .Select(result => result.Description)
            .ToList();
        if (violations.Count > 0)
        {
            throw new InvalidOperationException(
                "Dependencies not drawn in " + Diagram + ":\n" + string.Join("\n", violations));
        }
    }

    /// <summary>
    /// Rewrites the arrows of the diagram from the compiled code, between the components declared there by
    /// `python3 .github/scripts/architecture.py --write` (run it first), keeping the other lines. Runs only with
    /// ARCHITECTURE_DIAGRAM=write: every current dependency becomes allowed, so review the diff.
    /// </summary>
    ${test_attribute}
    public void WriteDiagram()
    {
        if (!Writing)
        {
            return;
        }
        var path = DiagramPath();
        var lines = File.ReadAllLines(path);
        var arrows = new SortedSet<string>(
            ComponentArrows(Declared(lines)).Select(a => "[" + a.From + "] --> [" + a.To + "]"),
            StringComparer.Ordinal);
        var kept = lines.Where(line => !Arrow.IsMatch(line) && line.Trim() != "@enduml");
        File.WriteAllLines(path, kept.Concat(arrows).Concat(new[] { "@enduml" }));
    }

    /// <summary>
    /// The tests mirror the components: a test type of TestsNamespace.X(.*) tests the component ${root}.X, or the
    /// root component when X is the last segment of ${root} and not a component; none sits in TestsNamespace itself.
    /// A test uses only the slow dependencies (the namespaces of the `' slow:` header lines of the diagram) its
    /// component uses, itself or through the components it uses.
    /// </summary>
    ${test_attribute}
    public void TestsFollowComponents()
    {
        if (Writing)
        {
            return;
        }
        var slow = File.ReadAllLines(DiagramPath()).Select(line => SlowLine.Match(line)).Where(match => match.Success)
            .SelectMany(match => match.Groups[1].Value.Split(' ', StringSplitOptions.RemoveEmptyEntries)).ToList();
        var types = CodeAndTests.Value.Types.ToList();
        var direct = new Dictionary<string, HashSet<string>>();
        var edges = new Dictionary<string, HashSet<string>>();
        foreach (var type in types.Where(type => !IsTest(type.Namespace.FullName)))
        {
            var from = ComponentOf(type.Namespace.FullName);
            if (from == null)
            {
                continue;
            }
            var uses = direct.TryGetValue(from, out var found) ? found : direct[from] = new HashSet<string>();
            var reaches = edges.TryGetValue(from, out var known) ? known : edges[from] = new HashSet<string>();
            foreach (var dependency in type.Dependencies)
            {
                var target = dependency.Target.Namespace.FullName;
                uses.UnionWith(SlowOf(target, slow));
                var to = IsTest(target) ? null : ComponentOf(target);
                if (to != null && to != from)
                {
                    reaches.Add(to);
                }
            }
        }
        var reach = direct.Keys.ToDictionary(component => component, component => Reached(component, direct, edges));
        var violations = new SortedSet<string>(StringComparer.Ordinal);
        foreach (var type in types.Where(type => IsTest(type.Namespace.FullName)))
        {
            if (type.FullName.StartsWith(typeof(ArchitectureTest).FullName!))
            {
                continue;
            }
            if (type.Namespace.FullName == TestsNamespace)
            {
                violations.Add(type.FullName + ": test at the root of " + TestsNamespace
                               + ", move it to the namespace of the component it tests");
                continue;
            }
            var component = TestedComponent(type.Namespace.FullName, reach.Keys);
            if (!reach.TryGetValue(component, out var allowed))
            {
                violations.Add(type.FullName + ": its namespace mirrors no component (" + component + " has no code)");
                continue;
            }
            foreach (var dependency in type.Dependencies)
            {
                var target = dependency.Target.Namespace.FullName;
                var used = new HashSet<string>(SlowOf(target, slow));
                var to = IsTest(target) ? null : ComponentOf(target);
                if (to != null && reach.TryGetValue(to, out var through))
                {
                    used.UnionWith(through);
                }
                foreach (var name in used.Where(name => !allowed.Contains(name)))
                {
                    violations.Add(type.FullName + " uses " + name + ", a slow dependency " + component + " does not use");
                }
            }
        }
        if (violations.Count > 0)
        {
            throw new InvalidOperationException(
                "Tests not following docs/design/tests.md:\n" + string.Join("\n", violations));
        }
    }

    /// <summary>Every arrow of the diagram is a dependency of the code: an allowed dependency gone is removed.</summary>
    ${test_attribute}
    public void EveryArrowIsUsed()
    {
        if (Writing)
        {
            return;
        }
        var lines = File.ReadAllLines(DiagramPath());
        var used = new HashSet<(string, string)>(ComponentArrows(Declared(lines)));
        var unused = lines.Select(line => Arrow.Match(line)).Where(match => match.Success)
            .Select(match => (From: match.Groups[1].Value, To: match.Groups[2].Value))
            .Where(arrow => !used.Contains(arrow))
            .Select(arrow => "[" + arrow.From + "] --> [" + arrow.To + "]")
            .ToList();
        if (unused.Count > 0)
        {
            throw new InvalidOperationException(
                "Arrows of " + Diagram + " the code no longer uses, to remove:\n" + string.Join("\n", unused));
        }
    }

    private static HashSet<string> Declared(IEnumerable<string> lines) => new(lines.Select(line => Declaration.Match(line))
        .Where(match => match.Success)
        .Select(match => match.Groups[1].Value));

    /// <summary>The dependencies of the code between two different components declared in the diagram.</summary>
    private static IEnumerable<(string From, string To)> ComponentArrows(HashSet<string> declared) =>
        (from type in Code.Value.Types
         let source = ComponentOf(type.Namespace.FullName)
         where source != null && declared.Contains(source)
         from dependency in type.Dependencies
         let target = ComponentOf(dependency.Target.Namespace.FullName)
         where target != null && target != source && declared.Contains(target)
         select (source, target)).Distinct();

    // The rules below read the code as top-level types (a nested or compiler-generated type counts as the type declaring
    // it; an attribute is no dependency) and check it against the violations frozen in their file of FrozenFolder, one
    // per line, which only shrinks: a new violation fails, and so does a frozen one that is gone, until its line is
    // removed. ARCHITECTURE_DIAGRAM=write writes a missing file with the violations of today: run it once, when the
    // rules are adopted on existing code.
    private const string FrozenFolder = "docs/architecture/frozen";

    // Provisional: the largest number of project types a type may depend on.
    private const int MaxProjectTypeDependencies = 40;

    /// <summary>Each top-level type of a component, with the other top-level types of the components it depends on.</summary>
    private static readonly Lazy<SortedDictionary<string, SortedSet<string>>> TypeGraph = new(() =>
    {
        var graph = new SortedDictionary<string, SortedSet<string>>(StringComparer.Ordinal);
        foreach (var type in Code.Value.Types.Where(t => ComponentOf(t.Namespace.FullName) != null))
        {
            var from = TopLevelType(type.FullName);
            if (!graph.TryGetValue(from, out var targets))
            {
                graph[from] = targets = new SortedSet<string>(StringComparer.Ordinal);
            }
            foreach (var dependency in type.Dependencies.Where(d => !IsAttribute(d)
                         && ComponentOf(d.Target.Namespace.FullName) != null))
            {
                var to = TopLevelType(dependency.Target.FullName);
                if (to != from)
                {
                    targets.Add(to);
                }
            }
        }
        return graph;
    });

    /// <summary>
    /// The model does not depend on the display: "type --> type", from a component of the `' model:` header lines of the
    /// diagram to one of its `' display:` lines. Without them, the rule checks nothing.
    /// </summary>
    ${test_attribute}
    public void TheModelNeverDependsOnTheDisplay()
    {
        var lines = File.ReadAllLines(DiagramPath());
        var model = HeaderNames(lines, ModelLine);
        var display = HeaderNames(lines, DisplayLine);
        var found = from pair in TypeGraph.Value
                    where model.Contains(ComponentOfType(pair.Key))
                    from to in pair.Value
                    where display.Contains(ComponentOfType(to))
                    select pair.Key + " --> " + to;
        Frozen("model_display.txt",
            "Dependencies of the model on the display (ArchitectureTest.TheModelNeverDependsOnTheDisplay).",
            found, (frozen, current) => frozen == current);
    }

    /// <summary>
    /// No cycle of dependencies between the top-level types of a component: "type --> type", every dependency inside the
    /// component that closes a cycle (the target depends back on the source, directly or not).
    /// </summary>
    ${test_attribute}
    public void NoClassCycleInAComponent()
    {
        var inside = TypeGraph.Value.ToDictionary(pair => pair.Key,
            pair => pair.Value.Where(to => ComponentOfType(to) == ComponentOfType(pair.Key)).ToList(),
            StringComparer.Ordinal);
        Frozen("class_cycles.txt", "Dependencies closing a cycle between top-level types of one component "
            + "(ArchitectureTest.NoClassCycleInAComponent).", CycleDependencies(inside),
            (frozen, current) => frozen == current);
    }

    /// <summary>
    /// A top-level type depends on at most MaxProjectTypeDependencies other top-level types of the project: "type: count".
    /// A frozen type passes while it depends on no more types than its frozen count; a count above today's fails until
    /// it is lowered, so the ceiling only goes down.
    /// </summary>
    ${test_attribute}
    public void TypesDependOnFewProjectTypes()
    {
        var found = TypeGraph.Value.Where(pair => pair.Value.Count > MaxProjectTypeDependencies)
            .Select(pair => pair.Key + ": " + pair.Value.Count);
        Frozen("type_sizes.txt", "Top-level types depending on more types of the project than "
            + "MaxProjectTypeDependencies, with their count (ArchitectureTest.TypesDependOnFewProjectTypes).",
            found, SizeCovers);
    }

    ${test_attribute}
    public void FrozenViolationsNameWhatIsNewAndWhatIsGone()
    {
        var frozen = new[] { "# header", "A --> B", "", "A --> C", "D: 45", "E: 41", "G: 30" };
        var message = FrozenDifferences("rule.txt", new[] { "A --> B", "A --> X", "D: 44", "F: 50", "G: 30" }, frozen,
            (f, c) => f == c || SizeCovers(f, c));
        var expected = string.Join("\n",
            "docs/architecture/frozen/rule.txt:",
            "New violations, to fix (never add them to the file):",
            "  A --> X",
            "  F: 50",
            "Frozen violations gone, to remove from the file:",
            "  line 4: A --> C",
            "  line 6: E: 41",
            "Frozen values above today's, to lower in the file:",
            "  line 5: D: 45, today D: 44");
        if (message != expected
            || !FrozenDifferences("rule.txt", new[] { "D: 46" }, new[] { "D: 45" }, SizeCovers).Contains("  D: 46"))
        {
            throw new InvalidOperationException("FrozenDifferences gave:\n" + message);
        }
    }

    private static HashSet<string> HeaderNames(IEnumerable<string> lines, Regex header) => new(lines
        .Select(line => header.Match(line)).Where(match => match.Success)
        .SelectMany(match => match.Groups[1].Value.Split(' ', StringSplitOptions.RemoveEmptyEntries)),
        StringComparer.Ordinal);

    /// <summary>The full name of the top-level type declaring the type of this full name.</summary>
    private static string TopLevelType(string fullName)
    {
        var name = fullName.Split('+')[0];
        var generic = name.IndexOf('<');
        return generic >= 0 ? name.Substring(0, generic) : name;
    }

    private static bool IsAttribute(ArchUnitNET.Domain.Dependencies.ITypeDependency dependency) =>
        dependency.GetType().Name.StartsWith("Attribute");

    // The graph holds only types of a component.
    private static string ComponentOfType(string fullName) =>
        ComponentOf(fullName.Substring(0, Math.Max(0, fullName.LastIndexOf('.')))) ?? "";

    /// <summary>The dependencies "from --> to" of the graph where "to" reaches "from" back: Tarjan's components.</summary>
    private static IEnumerable<string> CycleDependencies(Dictionary<string, List<string>> graph)
    {
        var index = new Dictionary<string, int>(StringComparer.Ordinal);
        var low = new Dictionary<string, int>(StringComparer.Ordinal);
        var stack = new Stack<string>();
        var onStack = new HashSet<string>(StringComparer.Ordinal);
        var componentOf = new Dictionary<string, int>(StringComparer.Ordinal);

        void Visit(string node)
        {
            index[node] = low[node] = index.Count;
            stack.Push(node);
            onStack.Add(node);
            foreach (var next in graph.TryGetValue(node, out var targets) ? targets : new List<string>())
            {
                if (!index.ContainsKey(next))
                {
                    Visit(next);
                    low[node] = Math.Min(low[node], low[next]);
                }
                else if (onStack.Contains(next))
                {
                    low[node] = Math.Min(low[node], index[next]);
                }
            }
            if (low[node] == index[node])
            {
                string member;
                do
                {
                    member = stack.Pop();
                    onStack.Remove(member);
                    componentOf[member] = index[node];
                } while (member != node);
            }
        }

        foreach (var node in graph.Keys.Where(n => !index.ContainsKey(n)))
        {
            Visit(node);
        }
        return from pair in graph
               from to in pair.Value
               where componentOf.ContainsKey(to) && componentOf[pair.Key] == componentOf[to]
               select pair.Key + " --> " + to;
    }

    // "Type: 45" frozen covers the same type with 45 dependencies or fewer.
    private static bool SizeCovers(string frozen, string current)
    {
        var f = frozen.Split(new[] { ": " }, StringSplitOptions.None);
        var c = current.Split(new[] { ": " }, StringSplitOptions.None);
        return f.Length == 2 && c.Length == 2 && f[0] == c[0]
            && int.TryParse(f[1], out var frozenCount) && int.TryParse(c[1], out var count) && count <= frozenCount;
    }

    /// <summary>
    /// Fails on the differences between the violations found and their frozen file; a missing file freezes none, and
    /// ARCHITECTURE_DIAGRAM=write writes it with the violations found.
    /// </summary>
    private static void Frozen(string file, string description, IEnumerable<string> found,
        Func<string, string, bool> covers)
    {
        var path = Path.Combine(ProjectRoot(), FrozenFolder, file);
        var current = found.Distinct().OrderBy(f => f, StringComparer.Ordinal).ToList();
        if (Writing)
        {
            if (!File.Exists(path))
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                File.WriteAllLines(path, new[] { "# " + description,
                    "# One frozen violation per line, sorted. Remove a line once its violation is fixed; never add one." }
                    .Concat(current));
            }
            return;
        }
        var lines = File.Exists(path) ? File.ReadAllLines(path) : new string[0];
        var message = FrozenDifferences(file, current, lines, covers);
        if (message.Length > 0)
        {
            throw new InvalidOperationException(message);
        }
    }

    /// <summary>
    /// The violations found that no frozen line covers, the frozen lines that cover none, and those that cover a
    /// violation without being equal to it (a ceiling above today's value), by line number; empty when they match. Blank
    /// lines and lines starting with # are no violation.
    /// </summary>
    private static string FrozenDifferences(string file, IReadOnlyCollection<string> found, IReadOnlyList<string> lines,
        Func<string, string, bool> covers)
    {
        var frozen = lines.Select((line, i) => (Line: i + 1, Text: line.Trim()))
            .Where(l => l.Text.Length > 0 && !l.Text.StartsWith("#"))
            .ToList();
        var added = found.Where(f => !frozen.Any(z => covers(z.Text, f))).OrderBy(f => f, StringComparer.Ordinal).ToList();
        var gone = frozen.Where(z => !found.Any(f => covers(z.Text, f))).ToList();
        var loose = frozen.Where(z => !found.Contains(z.Text))
            .Select(z => (z.Line, z.Text, Today: found.FirstOrDefault(f => covers(z.Text, f))))
            .Where(z => z.Today != null).ToList();
        if (added.Count == 0 && gone.Count == 0 && loose.Count == 0)
        {
            return "";
        }
        var message = new List<string> { FrozenFolder + "/" + file + ":" };
        if (added.Count > 0)
        {
            message.Add("New violations, to fix (never add them to the file):");
            message.AddRange(added.Select(a => "  " + a));
        }
        if (gone.Count > 0)
        {
            message.Add("Frozen violations gone, to remove from the file:");
            message.AddRange(gone.Select(g => "  line " + g.Line + ": " + g.Text));
        }
        if (loose.Count > 0)
        {
            message.Add("Frozen values above today's, to lower in the file:");
            message.AddRange(loose.Select(l => "  line " + l.Line + ": " + l.Text + ", today " + l.Today));
        }
        return string.Join("\n", message);
    }

    private static bool IsTest(string ns) => ns == TestsNamespace || ns.StartsWith(TestsNamespace + ".");

    private static string TestedComponent(string ns, IEnumerable<string> components)
    {
        var name = ns.Substring(TestsNamespace.Length + 1).Split('.')[0];
        var component = Root + "." + name;
        return !components.Contains(component) && name == Root.Split('.').Last() ? Root : component;
    }

    private static IEnumerable<string> SlowOf(string ns, IEnumerable<string> slow) =>
        slow.Where(name => ns == name || ns.StartsWith(name + "."));

    private static HashSet<string> Reached(string start, Dictionary<string, HashSet<string>> direct,
        Dictionary<string, HashSet<string>> edges)
    {
        var seen = new HashSet<string> { start };
        var todo = new Stack<string>(seen);
        var found = new HashSet<string>();
        while (todo.Count > 0)
        {
            var current = todo.Pop();
            found.UnionWith(direct.TryGetValue(current, out var uses) ? uses : Enumerable.Empty<string>());
            foreach (var next in edges.TryGetValue(current, out var targets) ? targets : Enumerable.Empty<string>())
            {
                if (seen.Add(next))
                {
                    todo.Push(next);
                }
            }
        }
        return found;
    }

    // Same forms as COMPONENT, ARROW and SLOW in .github/scripts/architecture.py.
    private static readonly Regex Declaration = new(@"^\s*\[([^\]]+)\]\s*<<");
    private static readonly Regex SlowLine = new(@"^\s*'\s*slow:(.*)$$");
    private static readonly Regex ModelLine = new(@"^\s*'\s*model:(.*)$$");
    private static readonly Regex DisplayLine = new(@"^\s*'\s*display:(.*)$$");
    private static readonly Regex Arrow = new(@"^\s*\[([^\]]+)\]\s*[-.]+(?:\w+[-.]+)?>\s*\[([^\]]+)\]\s*$$");

    private static string? ComponentOf(string ns)
    {
        if (ns == Root)
        {
            return Root;
        }
        return ns.StartsWith(Root + ".") ? Root + "." + ns.Substring(Root.Length + 1).Split('.')[0] : null;
    }

    private static string ProjectRoot() => Path.GetDirectoryName(Path.GetDirectoryName(DiagramPath()))!;

    private static string DiagramPath()
    {
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir != null; dir = dir.Parent)
        {
            var path = Path.Combine(dir.FullName, Diagram);
            if (File.Exists(path))
            {
                return path;
            }
        }
        throw new FileNotFoundException(Diagram + " not found above " + AppContext.BaseDirectory);
    }
}
