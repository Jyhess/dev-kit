"""End-to-end test of the .NET architecture set up by project-init: ArchitectureTest.cs (ArchUnitNET) and
architecture.py on a throwaway NUnit solution. Needs the .NET SDK and nuget.org, about a minute: runs only with
DEV_KIT_DOTNET_TEMPLATE=1, in the dotnet-template job of .github/workflows/verify.yml."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins" / "core" / "templates" / "github-scripts" / "architecture.py"
sys.path.insert(0, str(ROOT / "plugins" / "core" / "scripts"))
sys.path.insert(0, str(SCRIPT.parent))
import architecture  # noqa: E402
import init_architecture  # noqa: E402

ENABLED = os.environ.get("DEV_KIT_DOTNET_TEMPLATE") == "1"
TARGET_FRAMEWORK = "net8.0"
TEST_PACKAGES = {"Microsoft.NET.Test.Sdk": "17.8.0", "NUnit": "3.14.0", "NUnit3TestAdapter": "4.5.0",
                 "TngTech.ArchUnitNET": "0.13.5"}
NUGET_CONFIG = """<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <packageSources>
    <clear />
    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
  </packageSources>
</configuration>
"""
# A root class with field initialisers depends on itself; Billing depends on Orders.
SOURCES = {
    "Shop/Shop.cs": "namespace Acme.Shop;\n\npublic class Shop\n{\n    private static readonly Shop Instance = new();\n"
                    "    private readonly int count = 1;\n    public int Count => count;\n}\n",
    "Shop/Orders/Order.cs": "namespace Acme.Shop.Orders;\n\npublic class Order\n{\n    public decimal Total { get; } = 1m;\n}\n",
    "Shop/Billing/Invoice.cs": "namespace Acme.Shop.Billing;\n\npublic class Invoice\n{\n"
                               "    public Acme.Shop.Orders.Order Order { get; } = new();\n}\n",
}
ORDER_USING_BILLING = ("namespace Acme.Shop.Orders;\n\npublic class Order\n{\n"
                       "    public object Invoice { get; } = new Acme.Shop.Billing.Invoice();\n}\n")


def csproj(properties: str, items: str) -> str:
    return (f'<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n    <TargetFramework>{TARGET_FRAMEWORK}</TargetFramework>\n'
            f"    <Nullable>enable</Nullable>\n    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>\n{properties}"
            f"  </PropertyGroup>\n  <ItemGroup>\n{items}  </ItemGroup>\n</Project>\n")


@unittest.skipUnless(ENABLED, "DEV_KIT_DOTNET_TEMPLATE=1 not set")
class DotnetTemplateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.assertIsNotNone(shutil.which("dotnet"), "dotnet not found")
        self.write("nuget.config", NUGET_CONFIG)
        self.write("Shop/Shop.csproj", csproj("    <RootNamespace>Acme.Shop</RootNamespace>\n"
                                              "    <AssemblyName>AcmeShop</AssemblyName>\n", ""))
        packages = "".join(f'    <PackageReference Include="{n}" Version="{v}" />\n' for n, v in TEST_PACKAGES.items())
        self.write("Shop.Tests/Shop.Tests.csproj", csproj(
            "    <IsPackable>false</IsPackable>\n",
            packages + '    <ProjectReference Include="../Shop/Shop.csproj" />\n'))
        for path, text in SOURCES.items():
            self.write(path, text)
        found, notes = init_architecture.DotnetArchitecture.resolve(
            self.repo, {"project": "Shop.Tests/Shop.Tests.csproj", "main": "Shop/Shop.csproj"})
        self.assertIsNotNone(found, notes)
        changes, _ = found.plan(self.repo, {"name": "Shop"})
        for change in changes:
            change.apply()

    def write(self, path, text):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def run_command(self, *command, env=None):
        return subprocess.run(command, cwd=self.repo, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env={**os.environ, "DOTNET_NOLOGO": "1",
                                                     "DOTNET_CLI_TELEMETRY_OPTOUT": "1", **(env or {})})

    def check(self, *command, env=None):
        result = self.run_command(*command, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_written_diagram_passes_and_an_undrawn_dependency_fails(self):
        self.check(sys.executable, str(SCRIPT), "--write", ".")
        diagram = (self.repo / "docs/architecture.puml").read_text(encoding="utf-8")
        components = ["Acme.Shop", "Acme.Shop.Billing", "Acme.Shop.Orders"]
        for component in components:
            self.assertIn(f"[{component}] <<{architecture.stereotype(component, 'Acme.Shop', components)}>>\n",
                          diagram)
        self.check("dotnet", "test", "Shop.Tests", env={"ARCHITECTURE_DIAGRAM": "write"})
        diagram = (self.repo / "docs/architecture.puml").read_text(encoding="utf-8")
        self.assertTrue(diagram.endswith("[Acme.Shop.Billing] --> [Acme.Shop.Orders]\n@enduml\n"), diagram)
        self.check("dotnet", "test", "Shop.Tests")
        self.check(sys.executable, str(SCRIPT), ".")
        self.write("Shop/Orders/Order.cs", ORDER_USING_BILLING)
        result = self.run_command("dotnet", "test", "Shop.Tests")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Acme.Shop.Orders.Order does depend on Acme.Shop.Billing.Invoice", result.stdout)

    def test_an_unused_arrow_and_a_class_cycle_not_frozen_fail(self):
        """Order and Line form a cycle before the rules are adopted: it is frozen; Invoice and Payment's comes after."""
        self.write("Shop/Orders/Order.cs", "namespace Acme.Shop.Orders;\n\npublic class Order\n{\n"
                                           "    public decimal Total { get; } = 1m;\n    public Line NewLine() => new();\n}\n")
        self.write("Shop/Orders/Line.cs", "namespace Acme.Shop.Orders;\n\npublic class Line\n{\n"
                                          "    public Order NewOrder() => new();\n}\n")
        self.check(sys.executable, str(SCRIPT), "--write", ".")
        self.check("dotnet", "test", "Shop.Tests", env={"ARCHITECTURE_DIAGRAM": "write"})
        frozen = (self.repo / "docs/architecture/frozen/class_cycles.txt").read_text(encoding="utf-8")
        self.assertIn("Acme.Shop.Orders.Line --> Acme.Shop.Orders.Order\n", frozen)
        self.check("dotnet", "test", "Shop.Tests")
        diagram = self.repo / "docs/architecture.puml"
        drawn = diagram.read_text(encoding="utf-8")
        diagram.write_text(drawn.replace("@enduml", "[Acme.Shop.Orders] --> [Acme.Shop]\n@enduml"), encoding="utf-8")
        result = self.run_command("dotnet", "test", "Shop.Tests")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the code no longer uses, to remove:\n[Acme.Shop.Orders] --> [Acme.Shop]", result.stdout)
        diagram.write_text(drawn, encoding="utf-8")
        self.write("Shop/Billing/Payment.cs", "namespace Acme.Shop.Billing;\n\npublic class Payment\n{\n"
                                              "    public Invoice NewInvoice() => new();\n}\n")
        self.write("Shop/Billing/Invoice.cs", "namespace Acme.Shop.Billing;\n\npublic class Invoice\n{\n"
                                              "    public Acme.Shop.Orders.Order Order { get; } = new();\n"
                                              "    public Payment NewPayment() => new();\n}\n")
        result = self.run_command("dotnet", "test", "Shop.Tests")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("New violations, to fix (never add them to the file):\n  Acme.Shop.Billing.Invoice --> "
                      "Acme.Shop.Billing.Payment", result.stdout)

    def test_tests_mirror_the_components_and_use_only_their_slow_dependencies(self):
        """System.Net.Http stands for a slow dependency: Acme.Shop.Net uses it, Acme.Shop.Orders does not."""
        self.write("Shop/Net/Gateway.cs", "namespace Acme.Shop.Net;\n\npublic class Gateway\n{\n"
                                          "    public System.Net.Http.HttpClient Client { get; } = new();\n}\n")
        self.write("Shop.Tests/Net/GatewayTest.cs", nunit_test("Shop.Tests.Net", "GatewayTest",
                                                               "new Acme.Shop.Net.Gateway().Client"))
        self.write("Shop.Tests/Orders/OrderTest.cs", nunit_test("Shop.Tests.Orders", "OrderTest",
                                                                "new Acme.Shop.Orders.Order()"))
        self.write("Shop.Tests/Shop/ShopTest.cs", nunit_test("Shop.Tests.Shop", "ShopTest", "new Acme.Shop.Shop()"))
        self.check(sys.executable, str(SCRIPT), "--write", ".")
        self.check("dotnet", "test", "Shop.Tests", env={"ARCHITECTURE_DIAGRAM": "write"})
        diagram = self.repo / "docs/architecture.puml"
        self.assertIn("' slow:\n", diagram.read_text(encoding="utf-8"))
        diagram.write_text(diagram.read_text(encoding="utf-8").replace("' slow:\n", "' slow: System.Net.Http\n"),
                           encoding="utf-8")
        self.check("dotnet", "test", "Shop.Tests")
        self.write("Shop.Tests/Orders/OrderTest.cs", nunit_test("Shop.Tests.Orders", "OrderTest",
                                                                "new System.Net.Http.HttpClient()"))
        result = self.run_command("dotnet", "test", "Shop.Tests")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Shop.Tests.Orders.OrderTest uses System.Net.Http, a slow dependency Acme.Shop.Orders does not "
                      "use", result.stdout)
        self.write("Shop.Tests/Orders/OrderTest.cs", nunit_test("Shop.Tests.Orders", "OrderTest",
                                                                "new Acme.Shop.Orders.Order()"))
        self.write("Shop.Tests/FlatTest.cs", nunit_test("Shop.Tests", "FlatTest", "new Acme.Shop.Orders.Order()"))
        self.write("Shop.Tests/Stock/StockTest.cs", nunit_test("Shop.Tests.Stock", "StockTest", "1"))
        result = self.run_command("dotnet", "test", "Shop.Tests")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Shop.Tests.FlatTest: test at the root of Shop.Tests", result.stdout)
        self.assertIn("Shop.Tests.Stock.StockTest: its namespace mirrors no component", result.stdout)


def nunit_test(namespace: str, name: str, value: str) -> str:
    return (f"namespace {namespace};\n\npublic class {name}\n{{\n    [NUnit.Framework.Test]\n"
            f"    public void Builds() => NUnit.Framework.Assert.That({value}, NUnit.Framework.Is.Not.Null);\n}}\n")


if __name__ == "__main__":
    unittest.main()
