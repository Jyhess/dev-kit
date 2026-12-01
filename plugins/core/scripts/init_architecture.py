"""The checked architecture that init_project.py sets up: an architecture file checked by
.github/scripts/architecture.py, which the verification runs.

Each stack is one ArchitectureBase subclass of STACKS: its name, how it is detected, how the architecture answer
({"stack": name, and the stack's fields, given in the class docstring}) is completed from the project files, its
AGENTS.md text, and what it creates. resolve_architecture and plan_architecture are init_project.py's entry points.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from init_files import Change, copy_templates, plan_copy, read_json, write

ARCHITECTURE_SCRIPT = ".github/scripts/architecture.py"
ARCHITECTURE_TEMPLATE = {ARCHITECTURE_SCRIPT: "github-scripts/architecture.py"}
# The note of an updated copy of a template that changes the rules the architecture check applies.
ARCHITECTURE_UPDATE_NOTE = ("{} updated: run the architecture check and its tests, then declare the change in the "
                            "PR's `## Architecture changes` section")
DIAGRAM = "docs/architecture.puml"
EMPTY_DIAGRAM = "@startuml\n@enduml\n"
DIAGRAM_STACK = re.compile(r"(?m)^'\s*stack:\s*(\S+)")
SLOW_LINE = "' slow:"
SLOW_STEP = ("list with the user the slow dependencies (engine, UI framework, database, network) on the `slow` line "
             "of the architecture file")
MODEL_LINE = "' model:"
DISPLAY_LINE = "' display:"
MODEL_STEP = ("list with the user the model components and the display components on the `model` and `display` lines "
              "of the architecture file")


def create_architecture_file(target: Path, relative: str, text: str,
                             written: str = "components") -> list[Change]:
    """Create the architecture file unless it exists; the script writes its content after apply."""
    if (target / relative).exists():
        return []
    return [Change(f"create {relative} ({written} written after apply, see the note)", write(target / relative, text))]


def after_apply(steps: list[str]) -> str:
    """The note listing what to run once the changes are applied."""
    return "architecture, after apply: " + "; then ".join(steps)


def foreign_diagram(target: Path, stack: str) -> list[str]:
    """A note when docs/architecture.puml exists and belongs to another stack: it is kept and nothing is set up."""
    diagram = target / DIAGRAM
    if diagram.is_file() and stack not in DIAGRAM_STACK.findall(diagram.read_text(encoding="utf-8")):
        return [f"architecture: {DIAGRAM} already exists without `' stack: {stack}`, kept as it is; nothing set up"]
    return []


class ArchitectureBase:
    """A stack: a subclass defines each of these, the check excepted."""

    name: ClassVar[str]  # the `stack` of the architecture answer
    label: ClassVar[str]  # what detects it, in the note when no stack is found
    gitignore: ClassVar[str] = ""  # lines added to .gitignore
    ci_command: ClassVar[str] = ""  # command of verify.yml installing the check's dependencies
    python_project: ClassVar[bool] = False  # gets the Python lines of .gitignore

    @classmethod
    def detects(cls, target: Path) -> bool:
        """The project is of this stack, when the answer names none."""
        raise NotImplementedError

    @classmethod
    def resolve(cls, target: Path, given: dict) -> tuple[ArchitectureBase | None, list[str]]:
        """The architecture answer completed from the project files, or None with a note when it cannot apply."""
        raise NotImplementedError

    @property
    def check(self) -> str:
        """The command checking the architecture; a stack running it in its own environment overrides it."""
        return f"python3 {ARCHITECTURE_SCRIPT}"

    def instruction(self) -> str:
        """The stack's lines of the Architecture section of AGENTS.md."""
        raise NotImplementedError

    def plan(self, target: Path, answers: dict) -> tuple[list[Change], list[str]]:
        """The changes creating the architecture file and the stack's checks, and the notes for the user."""
        raise NotImplementedError


ARCHUNIT_PACKAGE = "TngTech.ArchUnitNET"
SKIPPED_FOLDERS = {"bin", "obj"}


@dataclass(frozen=True)
class TestFramework:
    package: str  # prefix of its package references, case-insensitive
    using: str
    class_attribute: str
    test_attribute: str


TEST_FRAMEWORKS = [
    TestFramework("xunit", "using Xunit;", "", "[Fact]"),
    TestFramework("NUnit", "using NUnit.Framework;", "[TestFixture]", "[Test]"),
    TestFramework("MSTest", "using Microsoft.VisualStudio.TestTools.UnitTesting;", "[TestClass]", "[TestMethod]"),
    TestFramework("gdUnit4", "using GdUnit4;", "[TestSuite]", "[TestCase]"),
]


def csproj_value(text: str, tag: str) -> str | None:
    found = re.search(rf"<{tag}>\s*([^<]+?)\s*</{tag}>", text)
    return found.group(1) if found else None


def csproj_files(target: Path) -> list[Path]:
    return [p for p in target.rglob("*.csproj")
            if not any(part.startswith(".") or part in SKIPPED_FOLDERS for part in p.relative_to(target).parts[:-1])]


@dataclass(frozen=True)
class DotnetArchitecture(ArchitectureBase):
    """{"project": test csproj, "main": main csproj, default project, "folder": folder of ArchitectureTest.cs, default
    the test csproj's}: docs/architecture.puml and ArchitectureTest.cs for the test framework of TEST_FRAMEWORKS."""

    name: ClassVar[str] = "dotnet"
    label: ClassVar[str] = ".NET (*.csproj)"
    project: str  # test csproj, relative to the project
    test: str  # path of ArchitectureTest.cs
    root: str  # root namespace of the main project
    assembly: str  # assembly of the main project
    namespace: str  # namespace of ArchitectureTest.cs
    exclude: tuple[str, ...]  # folders whose code is not checked (tests, Compile Remove)
    framework: TestFramework | None
    has_package: bool

    @classmethod
    def detects(cls, target: Path) -> bool:
        return bool(csproj_files(target))

    @classmethod
    def resolve(cls, target: Path, given: dict) -> tuple[DotnetArchitecture | None, list[str]]:
        if not csproj_files(target):
            return None, ["architecture: no .NET project (*.csproj) found, nothing set up"]
        project = given["project"]
        main = given.get("main", project)
        for path in (project, main):
            if not (target / path).is_file():
                return None, [f"architecture: {path} not found, nothing set up"]
        project_text = (target / project).read_text(encoding="utf-8-sig")
        main_text = (target / main).read_text(encoding="utf-8-sig")
        main_dir, project_dir = Path(main).parent, Path(project).parent
        folder = Path(given.get("folder", project_dir.as_posix()))
        root = csproj_value(main_text, "RootNamespace") or Path(main).stem
        exclude = [folder] if folder != main_dir else []
        if project != main and project_dir not in exclude:
            exclude.append(project_dir)
        exclude += [main_dir / f for f in re.findall(r'<Compile\s+Remove="([^"*]+?)/\*\*"', main_text)]
        packages = re.findall(r'<PackageReference\s+Include="([^"]+)"', project_text)
        framework = next((f for f in TEST_FRAMEWORKS if any(p.lower().startswith(f.package.lower()) for p in packages)),
                         None)
        return cls(
            project=project, test=(folder / "ArchitectureTest.cs").as_posix(), root=root,
            assembly=csproj_value(main_text, "AssemblyName") or Path(main).stem,
            namespace=(root + ".Tests") if project == main else
            (csproj_value(project_text, "RootNamespace") or Path(project).stem),
            exclude=tuple(e.as_posix() + "/" for e in exclude if e != Path(".")), framework=framework,
            has_package=any(p.lower() == ARCHUNIT_PACKAGE.lower() for p in packages)), []

    def instruction(self) -> str:
        return (f"- Components and their allowed dependencies: `docs/architecture.puml`, checked by `{self.test}` "
                "(ArchUnitNET, with the tests) and by `.github/scripts/architecture.py` (every namespace "
                "declared). Run both to check a change.")

    def diagram_header(self, answers: dict) -> str:
        return (f"' Components of {answers['name']}: one per namespace under the root, one arrow per allowed dependency.\n"
                f"' Checked by {self.test} (ArchUnitNET) and {ARCHITECTURE_SCRIPT} (every namespace declared).\n"
                f"' Rewrite them from the code: python3 {ARCHITECTURE_SCRIPT} --write (components), then\n"
                "' ARCHITECTURE_DIAGRAM=write dotnet test (arrows), then review.\n"
                "' stack: dotnet\n"
                f"' Tests: in {self.namespace}.<component>; a test uses only the slow dependencies its component "
                "uses.\n"
                f"{SLOW_LINE}\n"
                "' The types of the model components never depend on those of the display components (violations of "
                "existing code frozen in docs/architecture/frozen/).\n"
                f"{MODEL_LINE}\n"
                f"{DISPLAY_LINE}\n"
                f"' root: {self.root}\n"
                f"' exclude: {' '.join(self.exclude)}\n")

    def plan(self, target: Path, answers: dict) -> tuple[list[Change], list[str]]:
        changes = create_architecture_file(target, DIAGRAM, self.diagram_header(answers) + EMPTY_DIAGRAM)
        notes = []
        framework = self.framework
        if framework is None:
            notes.append(f"architecture: no known test framework in {self.project} "
                         f"({', '.join(f.package for f in TEST_FRAMEWORKS)}): ArchitectureTest.cs not created")
        else:
            test_changes, test_notes = plan_copy(target, self.test, "ArchitectureTest.cs", {
                "framework_using": framework.using + "\n", "namespace": self.namespace, "root": self.root,
                "assembly": self.assembly,
                "class_attribute": framework.class_attribute + "\n" if framework.class_attribute else "",
                "test_attribute": framework.test_attribute}, update_note=ARCHITECTURE_UPDATE_NOTE)
            changes += test_changes
            notes += test_notes
        steps = ([] if self.has_package else [f"dotnet add {self.project} package {ARCHUNIT_PACKAGE}"]) + [
            f"python3 {ARCHITECTURE_SCRIPT} --write (writes the components of {DIAGRAM} from the namespaces)",
            SLOW_STEP, MODEL_STEP,
            f"ARCHITECTURE_DIAGRAM=write dotnet test {self.project} (writes the arrows from the compiled code and "
            "freezes the violations of today in docs/architecture/frozen/)",
            "dotnet test and the verification must pass; show the diagram to the user"]
        notes.append(after_apply(steps))
        return changes, notes


CARGO_MANIFEST = "Cargo.toml"
CARGO_WORKSPACE = re.compile(r"(?m)^\s*\[workspace\]")


def is_cargo_workspace(target: Path) -> bool:
    manifest = target / CARGO_MANIFEST
    return manifest.is_file() and bool(CARGO_WORKSPACE.search(manifest.read_text(encoding="utf-8")))


@dataclass(frozen=True)
class RustArchitecture(ArchitectureBase):
    """{"exclude": crates that are not components, e.g. xtask}: for a Cargo workspace only, docs/architecture.puml,
    whose crates and arrows the script writes after apply (see the note); a diagram of another stack is kept and
    nothing is set up. A Cargo.toml without [workspace] (e.g. a Python extension) is not Rust."""

    name: ClassVar[str] = "rust"
    label: ClassVar[str] = "Rust (Cargo workspace)"
    exclude: tuple[str, ...]  # workspace crates that are not components

    @classmethod
    def detects(cls, target: Path) -> bool:
        return is_cargo_workspace(target)

    @classmethod
    def resolve(cls, target: Path, given: dict) -> tuple[RustArchitecture | None, list[str]]:
        if not (target / CARGO_MANIFEST).is_file():
            return None, ["architecture: no Cargo.toml found, nothing set up"]
        if not is_cargo_workspace(target):
            return None, ["architecture: single crate (no [workspace] in Cargo.toml): its components would be "
                          "modules, not checked; nothing set up"]
        if note := foreign_diagram(target, cls.name):
            return None, note
        return cls(exclude=tuple(given.get("exclude", ()))), []

    def instruction(self) -> str:
        return ("- Components (the crates of the Cargo workspace) and their allowed dependencies: "
                "`docs/architecture.puml`; a `<<restricted>>` crate may depend only on the external crates drawn. "
                f"Checked by `{self.check}`; `{self.check} --write` rewrites crates and arrows from the code.")

    def diagram_header(self, answers: dict) -> str:
        return ("' stack: rust\n"
                f"' Components of {answers['name']}: one per crate of the Cargo workspace, one arrow per allowed "
                "dependency (normal and build, not dev).\n"
                "' A <<restricted>> crate may depend only on the external crates drawn (<<external>>); "
                "the others are free.\n"
                "' A <<slow>> crate (engine, UI, database, network) may be a dev-dependency only of the crates that "
                "use it, directly or through their crates.\n"
                f"' Checked by {ARCHITECTURE_SCRIPT}. Rewrite the crates and arrows from the code: {self.check} "
                "--write, then review.\n"
                f"' exclude: {' '.join(self.exclude)}\n")

    def plan(self, target: Path, answers: dict) -> tuple[list[Change], list[str]]:
        changes = create_architecture_file(target, DIAGRAM, self.diagram_header(answers) + EMPTY_DIAGRAM, "crates")
        steps = [f"{self.check} --write (writes the crates and arrows of {DIAGRAM})",
                 "show the diagram to the user and mark with them the crates that are <<restricted>> (their external "
                 "dependencies are an allowlist) and declare the slow crates as `[name] <<slow>>`",
                 f"{self.check} --write again (draws their external crates)",
                 "the verification must pass"]
        return changes, [after_apply(steps)]


GRADLE_BUILD_FILES = ("build.gradle.kts", "build.gradle")
GRADLE_SETTINGS = ("settings.gradle.kts", "settings.gradle")
GRADLE_SKIPPED = {"build", "buildSrc", "node_modules"}
JVM_SOURCES = (".kt", ".java")
JVM_PACKAGE = re.compile(r"(?m)^\s*package\s+([A-Za-z_][\w.]*)")
VERSION_CATALOG = "gradle/libs.versions.toml"
ARCHUNIT_ARTIFACT = "com.tngtech.archunit:archunit"
# Latest stable ArchUnit when written (provisional).
ARCHUNIT_VERSION = "1.5.1"
ANDROID_PLUGIN = re.compile(r"com\.android\.|plugins\.android\.")
TOP_LEVEL_DEPENDENCIES = re.compile(r"(?m)^dependencies\s*\{[^\n]*\n")


@dataclass(frozen=True)
class JUnit:
    dependency: re.Pattern  # its dependency in a build file or a version catalog
    test_import: str


# JUnit 5 first: a project moving from 4 to 5 may still have the vintage junit:junit.
JUNITS = [JUnit(re.compile(r"junit-jupiter"), "import org.junit.jupiter.api.Test"),
          JUnit(re.compile(r"""junit:junit|group\s*=\s*["']junit["']"""), "import org.junit.Test")]


def is_gradle(target: Path) -> bool:
    return any((target / name).is_file() for name in GRADLE_SETTINGS + GRADLE_BUILD_FILES)


def jvm_sources(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.suffix in JVM_SOURCES and p.is_file()) if folder.is_dir() else []


def gradle_modules(target: Path) -> list[str]:
    """The folders (relative, "." for the root project) holding a Gradle build file and Kotlin or Java sources under
    src/main, outside build output and hidden folders."""
    found = []
    for folder, dirs, files in os.walk(target):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in GRADLE_SKIPPED)
        if any(name in files for name in GRADLE_BUILD_FILES) and jvm_sources(Path(folder) / "src" / "main"):
            found.append(Path(folder).relative_to(target).as_posix())
    return found


def common_package(packages: list[str]) -> str:
    """The deepest package holding all the given ones, "" when they share none."""
    common = packages[0].split(".") if packages else []
    for package in packages[1:]:
        parts = package.split(".")
        while common != parts[:len(common)]:
            common.pop()
    return ".".join(common)


def gradle_test_setup(text: str, groovy: bool, has_package: bool) -> str | None:
    """The build file with ArchUnit as a test dependency and the diagram and ARCHITECTURE_DIAGRAM as inputs of the
    tests, so that Gradle does not skip them as up to date when either changes; None when nothing is missing."""
    quote = "'" if groovy else '"'
    updated = text
    if not has_package:
        coordinates = f"{quote}{ARCHUNIT_ARTIFACT}:{ARCHUNIT_VERSION}{quote}"
        dependency = f"    testImplementation {coordinates}\n" if groovy else f"    testImplementation({coordinates})\n"
        block = TOP_LEVEL_DEPENDENCIES.search(updated)
        updated = (updated[:block.end()] + dependency + updated[block.end():] if block
                   else updated.rstrip("\n") + "\n\ndependencies {\n" + dependency + "}\n")
    if DIAGRAM not in updated:
        tasks = "tasks.withType(Test).configureEach {" if groovy else "tasks.withType<Test>().configureEach {"
        updated = (updated.rstrip("\n") + "\n\n// ArchitectureTest reads docs/architecture.puml and ARCHITECTURE_DIAGRAM: "
                   f"rerun the tests when either changes.\n{tasks}\n"
                   f"    inputs.file(rootProject.file({quote}{DIAGRAM}{quote}))\n"
                   f"    inputs.property({quote}architectureDiagram{quote}, "
                   f"providers.environmentVariable({quote}ARCHITECTURE_DIAGRAM{quote}).orElse({quote}{quote}))\n}}\n")
    return None if updated == text else updated


@dataclass(frozen=True)
class KotlinArchitecture(ArchitectureBase):
    """{"module": Gradle module folder, default the only one with Kotlin or Java sources under src/main ("." for the
    root project; several: a note, one module covered), "root": root package, default the common package of those
    sources, "folder": test sources folder of the module, default src/test/kotlin or src/test/java}:
    docs/architecture.puml, ArchitectureTest.kt for the JUnit version of the build file, ArchUnit as a test dependency
    and the diagram as a test input in the module's build file; a diagram of another stack is kept and nothing is set
    up."""

    name: ClassVar[str] = "kotlin"
    label: ClassVar[str] = "Kotlin (Gradle)"
    module: str  # folder of the Gradle module, "." for the root project
    build_file: str  # its build.gradle(.kts), relative to the project
    root: str  # root package
    test: str  # path of ArchitectureTest.kt
    framework: JUnit | None
    has_package: bool  # ArchUnit is already in the build file
    gradle_test: str  # command running the module's unit tests

    @property
    def sources(self) -> str:
        return ("" if self.module == "." else self.module + "/") + "src/main/"

    @classmethod
    def detects(cls, target: Path) -> bool:
        return is_gradle(target)

    @classmethod
    def resolve(cls, target: Path, given: dict) -> tuple[KotlinArchitecture | None, list[str]]:
        if not is_gradle(target):
            return None, ["architecture: no Gradle build (settings.gradle(.kts) or build.gradle(.kts)) found, nothing "
                          "set up"]
        if note := foreign_diagram(target, cls.name):
            return None, note
        modules = gradle_modules(target)
        module = given.get("module") or (modules[0] if len(modules) == 1 else None)
        if module is None:
            # TODO(#1): cover several Gradle modules.
            return None, ["architecture: " + (
                f"several Gradle modules with sources ({', '.join(modules)}): set `module` to one, the others are not "
                "covered yet" if modules else
                "no Gradle module with Kotlin or Java sources under src/main found, nothing set up")]
        if module not in modules:
            return None, [f"architecture: module {module} not found (build.gradle(.kts) and Kotlin or Java sources "
                          "under src/main), nothing set up"]
        folder = target / module
        build_file = next(folder / name for name in GRADLE_BUILD_FILES if (folder / name).is_file())
        build_text = build_file.read_text(encoding="utf-8")
        packages = [found.group(1) for path in jvm_sources(folder / "src" / "main")
                    if (found := JVM_PACKAGE.search(path.read_text(encoding="utf-8-sig")))]
        # The common package of the sources, not the Android `namespace`, which need not hold the code; `root`
        # overrides.
        root = given.get("root") or common_package(packages)
        if not root:
            return None, [f"architecture: no common package in {module}/src/main: set `root`, nothing set up"]
        test_folder = given.get("folder") or next(
            (f for f in ("src/test/kotlin", "src/test/java") if (folder / f).is_dir()), "src/test/kotlin")
        catalog = target / VERSION_CATALOG
        catalog_text = catalog.read_text(encoding="utf-8") if catalog.is_file() else ""
        framework = (next((j for j in JUNITS if j.dependency.search(build_text)), None)
                     or next((j for j in JUNITS if j.dependency.search(catalog_text)), None))
        task = "testDebugUnitTest" if ANDROID_PLUGIN.search(build_text) else "test"
        gradle = "./gradlew" if (target / "gradlew").is_file() else "gradle"
        prefix = "" if module == "." else ":" + module.replace("/", ":") + ":"
        return cls(
            module=module, build_file=build_file.relative_to(target).as_posix(), root=root,
            test=(Path(module) / test_folder / root.replace(".", "/") / "ArchitectureTest.kt").as_posix(),
            framework=framework, has_package="archunit" in build_text.lower(),
            gradle_test=f"{gradle} {prefix}{task}"), []

    def instruction(self) -> str:
        return (f"- Components (each package right under `{self.root}`) and their allowed dependencies: "
                f"`docs/architecture.puml`, checked by `{self.test}` (ArchUnit, with the unit tests: "
                f"`{self.gradle_test}`) and by `.github/scripts/architecture.py` (every package declared). Run both "
                f"to check a change. Rewrite them from the code: `{self.check} --write` (components), then "
                f"`ARCHITECTURE_DIAGRAM=write {self.gradle_test}` (arrows).\n"
                "- Declare dependencies in the version catalog `gradle/libs.versions.toml`, not as coordinates in "
                "the build files.")

    def diagram_header(self, answers: dict) -> str:
        return ("' stack: kotlin\n"
                f"' Components of {answers['name']}: one per package right under the root, one arrow per allowed "
                "dependency.\n"
                f"' Checked by {self.test} (ArchUnit) and {ARCHITECTURE_SCRIPT} (every package declared).\n"
                f"' Rewrite them from the code: {self.check} --write (components), then\n"
                f"' ARCHITECTURE_DIAGRAM=write {self.gradle_test} (arrows), then review.\n"
                "' Tests: in the package of what they test; a test uses only the slow dependencies its component "
                "uses.\n"
                f"{SLOW_LINE}\n"
                f"' root: {self.root}\n"
                f"' sources: {self.sources}\n")

    def plan(self, target: Path, answers: dict) -> tuple[list[Change], list[str]]:
        changes = create_architecture_file(target, DIAGRAM, self.diagram_header(answers) + EMPTY_DIAGRAM)
        notes = []
        if self.framework is None:
            notes.append(f"architecture: no JUnit 4 or 5 dependency in {self.build_file} or {VERSION_CATALOG}: "
                         "ArchitectureTest.kt not created")
        else:
            test_changes, test_notes = plan_copy(target, self.test, "ArchitectureTest.kt",
                                                 {"root": self.root, "test_import": self.framework.test_import},
                                                 update_note=ARCHITECTURE_UPDATE_NOTE)
            changes += test_changes
            notes += test_notes
        build_file = target / self.build_file
        updated = gradle_test_setup(build_file.read_text(encoding="utf-8"), build_file.suffix == ".gradle",
                                    self.has_package)
        if updated is not None:
            added = ([] if self.has_package else [f"ArchUnit {ARCHUNIT_VERSION} test dependency"]) + [
                "diagram as test input"]
            changes.append(Change(f"update {self.build_file} ({', '.join(added)})", write(build_file, updated)))
        steps = [f"{self.check} --write (writes the components of {DIAGRAM} from the packages)",
                 f"ARCHITECTURE_DIAGRAM=write {self.gradle_test} (writes the arrows from the compiled code)",
                 SLOW_STEP, f"{self.gradle_test} and the verification must pass; show the diagram to the user"]
        notes.append(after_apply(steps))
        return changes, notes


IMPORTLINTER = ".importlinter"
IMPORTLINTER_PACKAGE = "import-linter"
# Lock file -> (runner of the project environment, command adding import-linter to the dev dependencies).
PYTHON_TOOLS = {"uv.lock": ("uv run", f"uv add --dev {IMPORTLINTER_PACKAGE}"),
                "poetry.lock": ("poetry run", f"poetry add --group dev {IMPORTLINTER_PACKAGE}")}
PYTHON_MANIFESTS = ("pyproject.toml", "setup.py", "setup.cfg")
# Top-level folders never proposed as the root package.
NOT_PACKAGES = {"tests", "test", "docs", "scripts", "tools"}


def python_packages(target: Path) -> list[str]:
    """The candidate root packages: the packages of src/, else the top-level ones."""
    for base in (target / "src", target):
        found = sorted(d.name for d in base.glob("*/") if (d / "__init__.py").is_file()
                       and not d.name.startswith(".") and d.name not in NOT_PACKAGES)
        if found:
            return found
    return []


def existing_contracts(target: Path) -> str | None:
    """The file holding import-linter contracts not written by project-init, if any."""
    contracts = target / IMPORTLINTER
    if contracts.is_file():
        ours = re.search(r"(?m)^;\s*stack:\s*python\b", contracts.read_text(encoding="utf-8"))
        return None if ours else IMPORTLINTER
    for name, section in (("pyproject.toml", "[tool.importlinter"), ("setup.cfg", "[importlinter")):
        if (target / name).is_file() and section in (target / name).read_text(encoding="utf-8"):
            return name
    return None


@dataclass(frozen=True)
class PythonArchitecture(ArchitectureBase):
    """{"roots": root packages, default every package of src/ or of the top ("root": one package), "runner": prefix
    running the project environment, default from uv.lock or poetry.lock}: .importlinter, whose `allowed` contracts
    the script writes after apply (see the note); existing import-linter contracts are kept and nothing is set up."""

    name: ClassVar[str] = "python"
    label: ClassVar[str] = "Python (pyproject.toml)"
    python_project: ClassVar[bool] = True
    roots: tuple[str, ...]  # root packages
    runner: str  # prefix running a command in the project environment ("uv run", or empty)
    install: str | None  # command adding import-linter, None when no lock file tells how

    @property
    def check(self) -> str:
        return f"{self.runner} python {ARCHITECTURE_SCRIPT}".strip()

    @property
    def packages(self) -> str:
        """The root packages, as the AGENTS.md section names them."""
        return ("package " if len(self.roots) == 1 else "packages ") + ", ".join(f"`{r}`" for r in self.roots)

    @classmethod
    def detects(cls, target: Path) -> bool:
        return any((target / m).is_file() for m in PYTHON_MANIFESTS)

    @classmethod
    def resolve(cls, target: Path, given: dict) -> tuple[PythonArchitecture | None, list[str]]:
        existing = existing_contracts(target)
        if existing:
            return None, [f"architecture: {existing} already holds import-linter contracts, kept as they are; "
                          "nothing set up"]
        packages = python_packages(target)
        roots = tuple(given.get("roots") or ([given["root"]] if given.get("root") else packages))
        if not roots:
            return None, ["architecture: no Python package (folder with __init__.py) found, nothing set up"]
        for root in roots:
            if root not in packages:
                return None, [f"architecture: package {root} not found (src/{root}/ or {root}/ with __init__.py), "
                              "nothing set up"]
        lock = next((name for name in PYTHON_TOOLS if (target / name).is_file()), None)
        runner, install = PYTHON_TOOLS[lock] if lock else ("", None)
        return cls(roots=roots, runner=given.get("runner", runner), install=install), []

    def instruction(self) -> str:
        return (f"- Components (the `__init__` and the children of {self.packages}) and those each may import: the "
                f"`allowed` contracts of `.importlinter`, checked by `{self.check}` (every component declared, then "
                f"import-linter); `{self.check} --write` rewrites them from the code.")

    def contracts_header(self, answers: dict) -> str:
        return ("; stack: python\n"
                f"; Components of {answers['name']}: one `allowed` contract per child of a root package, listing the "
                "components it may import.\n"
                f"; Checked by {ARCHITECTURE_SCRIPT} (every child declared, then import-linter).\n"
                f"; Rewrite the contracts from the code: {self.check} --write, then review.\n"
                "; Tests: in tests/<child>/ (tests/<root>/ for the root); a test uses only the slow dependencies "
                "(top-level modules) its component uses.\n"
                "; slow:\n"
                "[importlinter]\n" + (f"root_package = {self.roots[0]}\n" if len(self.roots) == 1
                                       else "root_packages =\n" + "".join(f"    {r}\n" for r in self.roots)))

    def plan(self, target: Path, answers: dict) -> tuple[list[Change], list[str]]:
        changes = create_architecture_file(target, IMPORTLINTER, self.contracts_header(answers), "contracts")
        notes = []
        if self.install is None:
            notes.append(f"architecture: no uv.lock or poetry.lock: add {IMPORTLINTER_PACKAGE} to the project's "
                         "development dependencies")
        steps = ([self.install] if self.install else []) + [
            f"{self.check} --write (writes the contracts of {IMPORTLINTER})", SLOW_STEP,
            "the verification must pass; show the contracts to the user"]
        notes.append(after_apply(steps))
        return changes, notes


ARCHITECTURE_JSON = "docs/architecture.json"
DEPCRUISE_CONFIG = ".dependency-cruiser.cjs"
DEPCRUISE_CONFIGS = (".dependency-cruiser.js", DEPCRUISE_CONFIG, ".dependency-cruiser.mjs", ".dependency-cruiser.json")
DEPCRUISE_PACKAGE = "dependency-cruiser"
PACKAGE_JSON = "package.json"
JS_SOURCES = {".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx"}
JS_SKIPPED = {"node_modules"}
# Default roots of a JS/TS project, when they hold sources (Expo Router: app/).
JS_ROOTS = ("src", "app")


def js_files(target: Path) -> tuple[list[str], list[str]]:
    """The package.json files and the JS/TS sources of the project (relative, with /), outside node_modules and
    hidden folders."""
    manifests, sources = [], []
    for folder, dirs, files in os.walk(target):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in JS_SKIPPED)
        for name in sorted(files):
            relative = (Path(folder) / name).relative_to(target).as_posix()
            if name == PACKAGE_JSON:
                manifests.append(relative)
            elif Path(name).suffix in JS_SOURCES and not name.startswith("."):
                sources.append(relative)
    return manifests, sources


def js_architecture_file(target: Path) -> str | None:
    """The stack named by docs/architecture.json ("" when it names none or cannot be read), None without the file."""
    file = target / ARCHITECTURE_JSON
    if not file.is_file():
        return None
    try:
        content = read_json(file)
    except ValueError:
        return ""
    return str(content.get("stack", "")) if isinstance(content, dict) else ""


def npm_name(name: str) -> str:
    """A valid npm package name for the project."""
    return re.sub(r"[^a-z0-9._-]+", "-", name.lower()).strip("-._") or "project"


@dataclass(frozen=True)
class JsArchitecture(ArchitectureBase):
    """{"roots": folders whose sub-folders are the components, "." for the repository, default those of JS_ROOTS
    holding sources, else "."; "exclude": folders not checked}: for a package.json at the root, or JS/TS sources and
    no package.json at all, docs/architecture.json, .dependency-cruiser.cjs, a minimal package.json when there is
    none, node_modules/ in .gitignore and `npm ci` before the verification in verify.yml; the script writes the
    components after apply (see the note). package.json files only in sub-folders (a monorepo), an architecture file
    of another stack or an existing dependency-cruiser configuration: a note and nothing set up."""

    name: ClassVar[str] = "js"
    label: ClassVar[str] = "JS/TS"
    gitignore: ClassVar[str] = "\n# Node.js dependencies\nnode_modules/\n"
    ci_command: ClassVar[str] = "npm ci"
    roots: tuple[str, ...]  # folders whose sub-folders are the components, "." for the repository
    exclude: tuple[str, ...]  # folders whose code is not checked
    package_json: bool  # a package.json exists at the root
    has_package: bool  # dependency-cruiser is already a dependency

    @classmethod
    def detects(cls, target: Path) -> bool:
        return any(js_files(target))

    @classmethod
    def resolve(cls, target: Path, given: dict) -> tuple[JsArchitecture | None, list[str]]:
        manifests, sources = js_files(target)
        package_json = PACKAGE_JSON in manifests
        if manifests and not package_json:
            return None, [f"architecture: {', '.join(manifests)} but no package.json at the root: a monorepo, not "
                          "supported; nothing set up"]
        if not package_json and not sources:
            return None, ["architecture: no package.json nor JS/TS source found, nothing set up"]
        stack = js_architecture_file(target)
        if stack is not None and stack != cls.name:
            return None, [f"architecture: {ARCHITECTURE_JSON} already exists without `\"stack\": \"js\"`, kept as it "
                          "is; nothing set up"]
        configs = [name for name in DEPCRUISE_CONFIGS if (target / name).exists()]
        if configs and stack is None:
            return None, [f"architecture: {configs[0]} already exists, kept as it is; nothing set up"]
        roots = given.get("roots") or [r for r in JS_ROOTS if any(s.startswith(r + "/") for s in sources)] or ["."]
        missing = [r for r in roots if not (target / r).is_dir()]
        if missing:
            return None, [f"architecture: root {', '.join(missing)} not found, nothing set up"]
        package = read_json(target / PACKAGE_JSON) if package_json else {}
        has_package = any(DEPCRUISE_PACKAGE in package.get(key, {}) for key in ("devDependencies", "dependencies"))
        return cls(roots=tuple(roots), exclude=tuple(given.get("exclude", ())), package_json=package_json,
                   has_package=has_package), []

    def instruction(self) -> str:
        return ("- Components (each folder right under a root) and those each may import: `docs/architecture.json`, "
                f"checked with dependency-cruiser by `{self.check}`; `{self.check} --write` rewrites it from the code.")

    def plan(self, target: Path, answers: dict) -> tuple[list[Change], list[str]]:
        content = {"stack": self.name,
                   "comment": f"Components of {answers['name']}: each folder right under a root, with the components "
                              f"it may import. Checked by {ARCHITECTURE_SCRIPT} (dependency-cruiser). Rewrite the "
                              f"components from the code: {self.check} --write, then review. Tests: in the "
                              "folder of their component; a test uses only the `slow` packages its component uses.",
                   "roots": list(self.roots), "exclude": list(self.exclude), "slow": [],
                   "components": {}}
        changes = create_architecture_file(target, ARCHITECTURE_JSON,
                                           json.dumps(content, indent=2, ensure_ascii=False) + "\n")
        config_changes, notes = copy_templates(target, {DEPCRUISE_CONFIG: "dependency-cruiser.cjs"})
        changes += config_changes
        if not self.package_json:
            package = {"name": npm_name(answers["name"]), "private": True}
            changes.append(Change(f"create {PACKAGE_JSON} (to install {DEPCRUISE_PACKAGE})",
                                  write(target / PACKAGE_JSON, json.dumps(package, indent=2) + "\n")))
        steps = ([] if self.has_package else [f"npm install --save-dev {DEPCRUISE_PACKAGE}"]) + [
            f"{self.check} --write (writes the components of {ARCHITECTURE_JSON})", SLOW_STEP,
            f"the verification must pass; show {ARCHITECTURE_JSON} to the user"]
        notes.append(after_apply(steps))
        return changes, notes


# The `stack` of the architecture answer -> its class, in the order the stack is inferred when the answer names none.
STACKS: dict[str, type[ArchitectureBase]] = {cls.name: cls for cls in (
    DotnetArchitecture, RustArchitecture, KotlinArchitecture, PythonArchitecture, JsArchitecture)}


def infer_stack(target: Path) -> str | None:
    return next((name for name, cls in STACKS.items() if cls.detects(target)), None)


def resolve_architecture(target: Path, answers: dict) -> tuple[ArchitectureBase | None, list[str]]:
    """The architecture answer completed from the project files, or None with a note when it cannot apply."""
    given = answers.get("architecture")
    if not given:
        return None, []
    stack = given.get("stack") or infer_stack(target)
    if stack is None:
        labels = [cls.label for cls in STACKS.values()]
        return None, [f"architecture: no {', '.join(labels[:-1])} or {labels[-1]} project found, nothing set up"]
    if stack not in STACKS:
        return None, [f"architecture: stack {stack} not supported ({', '.join(STACKS)}), nothing set up"]
    return STACKS[stack].resolve(target, given)


def plan_architecture(target: Path, answers: dict) -> tuple[list[Change], list[str]]:
    """The stack's changes and notes, and the copy of the check script."""
    architecture = answers.get("architecture")
    if not architecture:
        return [], []
    changes, notes = architecture.plan(target, answers)
    script_changes, script_notes = copy_templates(target, ARCHITECTURE_TEMPLATE, ARCHITECTURE_UPDATE_NOTE)
    return changes + script_changes, notes + script_notes
