"""Terraform: dependencies, local modules, unused variables, state files and comments."""

import unittest
import urllib.parse
from pathlib import Path

from clerk_of_works import code, deps, stacks, terraform
from clerk_of_works.checks import comments, files, imports, quality, shape
from clerk_of_works.config import load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo

PROVIDERS = """terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    random = { source = "hashicorp/random" }
  }
}
"""


def _all_added(repo, path, text):
    repo.write(path, text)
    return FileChange(path, added=list(enumerate(text.split("\n"), start=1)))


class ReaderTests(unittest.TestCase):
    def test_blocks(self):
        text = PROVIDERS + (
            'module "vpc" {\n  source = "terraform-aws-modules/vpc/aws"\n'
            '  tags = {\n    version = "not the module version"\n  }\n}\n'
            'variable "region" {\n  type = string\n}\n'
            'locals {\n  name = "app"\n  tags = { a = 1 }\n}\n'
        )
        got = [
            (b.kind, b.name, b.attributes.get("version", (0, ""))[1]) for b in terraform.read(text)
        ]
        self.assertEqual(got, [
            ("provider", "aws", "~> 5.0"),
            ("provider", "random", ""),
            ("module", "vpc", ""),
            ("variable", "region", ""),
            ("local", "name", ""),
            ("local", "tags", ""),
        ])  # fmt: skip

    def test_addresses(self):
        self.assertTrue(terraform.is_registry("terraform-aws-modules/iam/aws//modules/role"))
        self.assertEqual(terraform.address("ns/name/aws//sub"), "ns/name/aws")
        self.assertFalse(terraform.is_registry("git::https://example.com/net.git?ref=v1"))
        self.assertFalse(terraform.is_registry("./modules/net"))

    def test_masking_handles_heredocs_and_templates(self):
        text = 'policy = <<EOF\n{ "a": 1 }\nEOF\nx = "[${join(", ", var.ips)}]" # {\n}\n'
        masked = code.mask("main.tf", text)
        self.assertNotIn("{", "".join(masked[:4]))
        self.assertEqual(masked[4], "}")


class DependencyTests(unittest.TestCase):
    def test_unpinned_modules_and_providers(self):
        with TempRepo() as repo:
            text = PROVIDERS + (
                'module "vpc" {\n  source = "terraform-aws-modules/vpc/aws"\n}\n'
                'module "pinned" {\n  source  = "terraform-aws-modules/vpc/aws"\n'
                '  version = "~> 5.0"\n}\n'
                'module "net" {\n  source = "git::https://example.com/net.git"\n}\n'
                'module "tagged" {\n  source = "git::https://example.com/net.git?ref=v1.2.0"\n}\n'
                'module "local" {\n  source = "./modules/x"\n}\n'
            )
            change = _all_added(repo, "infra/main.tf", text)
            config = load(repo.root)
            unpinned = [f.message for f in deps.unpinned([change], config)]
            self.assertEqual(len(unpinned), 3, unpinned)
            self.assertTrue(any("hashicorp/random" in m for m in unpinned))
            self.assertTrue(any("no ?ref=" in m for m in unpinned))
            sourced = [f.message for f in deps.sources([change], config)]
            self.assertEqual(len(sourced), 1)  # the git module without a ref

    def test_providers_need_the_lock_file_updated(self):
        with TempRepo() as repo:
            repo.write("infra/.terraform.lock.hcl", "# lock\n")
            change = _all_added(repo, "infra/versions.tf", PROVIDERS)
            drift = deps.lockfile_drift([change], load(repo.root))
            self.assertEqual([f.message for f in drift], [
                "new dependencies but .terraform.lock.hcl did not change"
            ])  # fmt: skip
            lock = FileChange("infra/.terraform.lock.hcl", added=[(1, "x")])
            self.assertEqual(deps.lockfile_drift([change, lock], load(repo.root)), [])

    def test_registry_lookups(self):
        with TempRepo() as repo:
            text = (
                'module "a" {\n  source = "registry.terraform.io/ns/made-up/aws"\n'
                '  version = "1.0.0"\n}\n'
                'module "b" {\n  source = "app.terraform.io/org/net/aws"\n  version = "1.0.0"\n}\n'
            ) + PROVIDERS
            change = _all_added(repo, "main.tf", text)
            asked = []

            def fetch(url):
                asked.append(url)
                return None if "made-up" in url else {"versions": []}

            found = deps.verify([change], load(repo.root), fetch)
            self.assertIn("https://registry.terraform.io/v1/modules/ns/made-up/aws/versions", asked)
            self.assertIn(
                "https://registry.terraform.io/v1/providers/hashicorp/aws/versions", asked
            )
            hosts = {urllib.parse.urlsplit(url).hostname for url in asked}
            self.assertEqual(hosts, {"registry.terraform.io"})  # the private host is not asked
            self.assertEqual([f.rule for f in found], ["dependency-missing"])


class CheckTests(unittest.TestCase):
    def test_local_module_paths_must_exist(self):
        with TempRepo() as repo:
            repo.write("modules/net/main.tf", "")
            ok = _all_added(repo, "main.tf", 'module "a" {\n  source = "./modules/net"\n}\n')
            self.assertEqual(imports.invented_imports([ok], load(repo.root)), [])
            bad = _all_added(repo, "main.tf", 'module "a" {\n  source = "./modules/nets"\n}\n')
            self.assertEqual(len(imports.invented_imports([bad], load(repo.root))), 1)

    def test_unused_variables_and_locals(self):
        with TempRepo() as repo:
            repo.write(
                "infra/main.tf", 'resource "x" "y" {\n  name = "${var.used}-${local.kept}"\n}\n'
            )
            text = (
                'variable "used" {}\nvariable "spare" {}\nlocals {\n  kept = "a"\n  dead = "b"\n}\n'
            )
            change = _all_added(repo, "infra/variables.tf", text)
            repo.git("add", "-A")
            found = [f.message for f in shape.unused_code([change], load(repo.root))]
            self.assertEqual(found, [
                "new Terraform variable `spare` is not used anywhere in the repository",
                "new Terraform local `dead` is not used anywhere in the repository",
            ])  # fmt: skip

    def test_state_and_provider_folders_are_forbidden(self):
        config = load(Path("."))
        for path in ("terraform.tfstate", "envs/prod/terraform.tfstate.backup",
                     "infra/.terraform/providers/aws"):  # fmt: skip
            with self.subTest(path=path):
                self.assertTrue(files.is_forbidden(path, config))
        self.assertFalse(files.is_forbidden("infra/main.tf", config))

    def test_commented_out_resources(self):
        lines = ['# resource "aws_s3_bucket" "logs" {', '#   bucket = "logs"', "# }"]
        self.assertEqual(len(list(comments._runs("main.tf", list(enumerate(lines, 1))))), 1)
        prose = ["# Buckets are created per environment, because", "# names are global."]
        self.assertEqual(list(comments._runs("main.tf", list(enumerate(prose, 1)))), [])

    def test_infrastructure_code_does_not_need_a_test_by_default(self):
        config = load(Path("."))
        change = FileChange("infra/main.tf", added=[(n, f"x{n} = 1") for n in range(1, 40)])
        self.assertEqual(quality.untested_change([change], config), [])
        self.assertTrue(quality._is_test("tests/vpc.tftest.hcl", config))

    def test_terraform_projects_are_detected(self):
        with TempRepo() as repo:
            repo.write("main.tf", "")
            found = stacks.detect(repo.root)
            self.assertEqual(
                (found.stack, found.lint), ("Terraform", "terraform fmt -check -recursive")
            )
            repo.write(".tflint.hcl", "")
            self.assertEqual(stacks.detect(repo.root).lint, "tflint --recursive")


if __name__ == "__main__":
    unittest.main()
