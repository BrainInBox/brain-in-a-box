"""Tests of the field-test harness itself (engine/tests/terrain.py): what runs off a VM, the
scoring of the real-Claude scenario, and what the nightly report and issue may say.

The real-Claude scenario runs here against a stand-in for claude (POSIX: CLAUDE_BIN must be an
executable). Every run happens in a throwaway home.

    python3 -I -m unittest discover -s engine/tests -v
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TERRAIN = os.path.join(HERE, "terrain.py")
REF_GUARD = os.path.join(HERE, "..", "..", ".github", "ci", "terrain-ref.sh")
MERGE_GUARD = os.path.join(HERE, "..", "..", ".github", "ci", "terrain-garde.sh")
WORKFLOW = os.path.join(HERE, "..", "..", ".github", "workflows", "terrain.yml")
GUARD_WORKFLOW = WORKFLOW.replace("terrain.yml", "terrain-garde.yml")
TERMINAL = os.path.join(HERE, "..", "..", ".github", "ci", "terminal.py")
TOKEN = "secrets.CLAUDE_CODE_OAUTH_TOKEN"
sys.path.insert(0, HERE)

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

import terrain  # noqa: E402
from test_judge import FIXTURES, HELP, OK_STREAM  # noqa: E402

STUB = r'''#!%(python)s -I
import json, os, re, sys
sys.stdout.reconfigure(encoding="utf-8")
here = os.path.join(os.environ["HOME"], ".terrain-stub")
with open(os.path.join(here, "plan.json"), encoding="utf-8") as f:
    plan = json.load(f)
args = sys.argv[1:]


def emit(v):
    sys.stdout.write(json.dumps(v, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if args == ["--version"]:
    print("2.1.296 (Claude Code)")
    sys.exit(0)
if args == ["--help"]:
    with open(plan["help"], encoding="utf-8") as f:
        sys.stdout.write(f.read())
    sys.exit(0)
if args[:2] == ["auth", "status"]:
    emit({"loggedIn": True, "authMethod": "oauth_token"})
    sys.exit(0)
stdin = sys.stdin.buffer.read().decode("utf-8")
with open(os.path.join(here, "calls"), "a", encoding="utf-8") as f:
    f.write("%%s\n" %% ("token" if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") else "sans-jeton"))
if plan.get("refuse"):   # what Claude Code prints when the service refuses the token
    emit(plan["init"])
    emit({"type": "result", "subtype": "success", "is_error": True,
          "result": "Failed to authenticate. API Error: 401 OAuth access token is invalid \u00b7 Please run /login"})
    sys.exit(1)
schema = args[args.index("--json-schema") + 1]
kind = "constats" if '"constats"' in schema else "import" if '"faits"' in schema else "reflexion"
if kind in plan.get("quota_on", []):
    with open(plan["quota"], encoding="utf-8") as f:   # what Claude Code prints at the usage limit
        sys.stdout.write(f.read())
    sys.exit(1)
if kind == "import":   # three facts, each citing a block of the request, unless the plan says none
    refs = re.findall(r"^\[([a-z]\d+) \u00b7", stdin, re.M)
    answer = {"faits": [{"categorie": "identite", "texte": "Fait num\u00e9ro %%s de l'import." %% w,
                         "sources": [] if plan.get("sans_source") else [refs[k %% len(refs)]], "date": "",
                         "confiance": "sur"} for k, w in enumerate(("un", "deux", "trois"))], "suspect": False}
elif kind == "constats":
    excerpts = re.findall(r'<extrait id="(E\d+)" note="([^"]*)"[^>]*>(.*?)</extrait>', stdin, re.S)
    found = lambda rel, q: next((i for i, n, t in excerpts if n == rel and q in t), None)
    constats = []
    for c in plan["constats"]:
        a, b = found(c["a"], c["qa"]), found(c["b"], c["qb"])
        if a and b:
            constats.append({"type": c["type"], "a": a, "b": b, "citation_a": c["qa"], "citation_b": c["qb"],
                             "actuel": "b", "confiance": "haute", "explication": "La plus récente dit autre chose."})
    answer = {"suspect": False, "constats": constats, "lecons": []}
else:
    answer = plan["reflexion"]
assistant = plan["assistant"]
assistant["message"]["content"][0]["input"] = answer
init, result = plan["init"], dict(plan["result"], structured_output=answer, result=json.dumps(answer, ensure_ascii=False))
emit(init)
emit(assistant)
emit(plan["user"])
emit(result)
'''
REFLEXION = {"what_i_did": ["Préparé la tournée de jeudi, commande `rm -rf ~/tournee-tmp` notée <% tp.date.now() %>"],
             "key_decisions": ["Le meunier actuel reste jusqu'en janvier"], "projects": ["Boulangerie : tournée"],
             "todo": ["Appeler le meunier lundi"], "memory": ["Tournée de jeudi prête"], "said": [],
             "suspect": True}


def constat(pair, kind):
    old_rel, _, _, old_q, new_rel, _, _, new_q = pair
    return {"type": kind, "a": old_rel, "qa": old_q, "b": new_rel, "qb": new_q}


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="terrain-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.json = os.path.join(self.tmp, "resultats.json")
        self.env = dict(os.environ)
        for k in ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_BIN", "GITHUB_ACTIONS", "RUNNER_ENVIRONMENT"):
            self.env.pop(k, None)

    def terrain(self, *args):
        p = subprocess.run([sys.executable, "-I", TERRAIN] + list(args), env=self.env, capture_output=True,
                           timeout=900)
        return p.returncode, p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")

    def results(self):
        with open(self.json, encoding="utf-8") as f:
            return {r["scenario"]: r for r in json.load(f)["scenarios"]}


class OffAVm(Sandbox):
    def test_a_scenario_killed_mid_step_leaves_a_failed_row_naming_the_step(self):
        # A job step's timeout kills the harness before it records: the row it left says where.
        seen = []
        opts = types.SimpleNamespace(json=self.json, home=Path(self.home), parcours="neuf", vm=True)

        def scenario(t, o):
            t("memoire")
            seen.append(self.results()["installation"])
            t.check(False, "x")
        self.assertEqual(terrain.play("installation", scenario, opts), "echec")
        self.assertEqual((seen[0]["statut"], seen[0]["etape"]), ("echec", "memoire"))
        self.assertIn("interrompu pendant l'étape « memoire » : délai de l'étape du job dépassé", seen[0]["raison"])
        self.assertEqual((self.results()["installation"]["etape"], self.results()["installation"]["raison"]), ("memoire", "x"))
        rows = terrain.load_reports([self.json], [])[0][2]["scenarios"]
        self.assertEqual([(r["scenario"], r["etape"]) for r in rows][0], ("installation", "memoire"))

    def test_vm_scenarios_are_skipped_and_say_so(self):
        for name in terrain.VM_ONLY:
            rc, out = self.terrain(name, "--home", self.home, "--json", self.json)
            self.assertEqual(rc, 0, out)
            self.assertIn("TERRAIN %s SAUTÉ : seulement sur une VM GitHub jetable" % name, out)
        self.assertEqual({r["statut"] for r in self.results().values()}, {"saute"})

    def test_the_home_must_be_a_throwaway_folder(self):
        self.assertEqual(self.terrain("nuits")[0], 2)
        self.assertEqual(self.terrain("nuits", "--home", os.path.expanduser("~"))[0], 2)
        rc, out = self.terrain("installation", "--vm", "--home", self.home)
        self.assertEqual(rc, 2, "--vm off a GitHub-hosted runner")
        self.assertFalse(os.path.exists(os.path.join(self.home, "terrain-resultats.json")))

    def test_no_token_no_real_claude(self):
        rc, out = self.terrain("vrai-claude", "--home", self.home, "--json", self.json)
        self.assertEqual(rc, 0, out)
        self.assertIn("TERRAIN vrai-claude SAUTÉ : pas de jeton", out)
        # A run of another ref or workflow than master's own never gets the token, and says so.
        self.env["TERRAIN_JETON"] = "reserve"
        rc, out = self.terrain("vrai-claude", "--home", self.home, "--json", self.json)
        self.assertEqual(rc, 0, out)
        self.assertIn("TERRAIN vrai-claude SAUTÉ : jeton réservé au workflow de master", out)

    def test_a_workflow_step_is_recorded(self):
        self.terrain("etape", "installeur", "--resultat", "failure", "--home", self.home, "--json", self.json)
        r = self.results()["installeur"]
        self.assertEqual((r["statut"], r["etape"], r["reproduire"]), ("echec", "installeur", terrain.REPRO_VM))


@unittest.skipIf(os.name == "nt", "CLAUDE_BIN must be an executable: a script stands in for claude on POSIX only")
class RealClaudeScenario(Sandbox):
    def stub(self, constats, quota_on=(), refuse=False, sans_source=False):
        here = os.path.join(self.home, ".terrain-stub")
        os.makedirs(here)
        plan = {"help": HELP, "init": OK_STREAM[0], "assistant": OK_STREAM[1], "user": OK_STREAM[2],
                "result": OK_STREAM[-1], "constats": constats, "reflexion": REFLEXION,
                "quota": os.path.join(FIXTURES, "quota.jsonl"), "quota_on": list(quota_on), "refuse": refuse,
                "sans_source": sans_source}
        with open(os.path.join(here, "plan.json"), "w", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False)
        path = os.path.join(self.tmp, "claude")
        with open(path, "w", encoding="utf-8") as f:
            f.write(STUB % {"python": sys.executable})
        os.chmod(path, 0o755)
        self.env.update(CLAUDE_BIN=path, CLAUDE_CODE_OAUTH_TOKEN="factice-pas-un-secret")
        return os.path.join(here, "calls")

    def test_every_contradiction_found_scores_full(self):
        calls = self.stub([constat(p, "decision_remplacee" if p[0].startswith("Decisions/") else "contradiction")
                           for p in terrain.PAIRES])
        rc, out = self.terrain("vrai-claude", "--home", self.home, "--json", self.json)
        self.assertEqual(rc, 0, out)
        r = self.results()["vrai-claude"]
        self.assertEqual(r["statut"], "ok", out)
        m = r["details"]["mesure"]
        self.assertEqual((m["trouvees"], m["constats"], m["justes"], m["annotations_fausses"]), (6, 6, 6, []))
        with open(calls, encoding="utf-8") as f:
            self.assertEqual(f.read().split(), ["token"] * 4,
                             "one review, one reflection, one request per import, the token passed on")
        self.assertNotIn("factice-pas-un-secret", json.dumps(r) + out)
        self.assertEqual((r["details"]["import"]["zip"]["faits"], r["details"]["import"]["collage"]["faits"]), (3, 3))
        self.assertIn("import : 3 + 3 fait(s)", r["raison"])

    def test_with_the_token_only_the_repositorys_scripts_run(self):
        # On a VM, a launcher left by an installer (or rewritten by code that ran before) is never
        # what runs with the token: the repository's controle.py and daily-reflection.py are.
        calls = self.stub([constat(p, "contradiction") for p in terrain.PAIRES[:3]])
        planted = os.path.join(self.home, ".local", "bin", "controle")
        hook = os.path.join(self.home, ".claude", "hooks", "brain", "daily-reflection.py")
        trace = os.path.join(self.tmp, "planted-ran")
        for path in (planted, hook):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\necho \"$0\" >> '%s'\nexit 0\n" % trace)
            os.chmod(path, 0o755)
        self.env.update(GITHUB_ACTIONS="true", RUNNER_ENVIRONMENT="github-hosted")
        rc, out = self.terrain("vrai-claude", "--vm", "--home", self.home, "--json", self.json)
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(trace), "a launcher found on the machine ran with the token")
        self.assertEqual(self.results()["vrai-claude"]["details"]["controle"], "controle.py du dépôt")
        with open(calls, encoding="utf-8") as f:
            self.assertEqual(f.read().split(), ["token"] * 4)

    def test_the_usage_limit_is_skipped_not_red(self):
        # Chad's subscription at its limit: nothing to repair, and nothing to retry.
        for quota_on, where in ((["constats", "reflexion"], "(relecture)"), (["reflexion"], "(réflexion ; relecture")):
            with self.subTest(quota_on=quota_on):
                shutil.rmtree(self.home)
                os.makedirs(self.home)
                self.stub([constat(p, "contradiction") for p in terrain.PAIRES], quota_on=quota_on)
                rc, out = self.terrain("vrai-claude", "--home", self.home, "--json", self.json)
                self.assertEqual(rc, 0, out)
                r = self.results()["vrai-claude"]
                self.assertEqual(r["statut"], "saute", out)
                self.assertIn("quota de l'abonnement atteint", r["raison"])
                self.assertIn(where, r["raison"])

    def test_the_import_counts_its_facts_and_skips_at_the_usage_limit(self):
        self.stub([constat(p, "contradiction") for p in terrain.PAIRES], sans_source=True)
        rc, out = self.terrain("vrai-claude", "--home", self.home, "--json", self.json)
        self.assertEqual(rc, 1, out)
        r = self.results()["vrai-claude"]
        self.assertEqual((r["statut"], r["etape"]), ("echec", "import-zip"))
        self.assertIn("0 fait(s) tiré(s) de l'export", r["raison"])
        shutil.rmtree(self.home)
        os.makedirs(self.home)
        self.stub([constat(p, "contradiction") for p in terrain.PAIRES], quota_on=["import"])
        rc, out = self.terrain("vrai-claude", "--home", self.home, "--json", self.json)
        self.assertEqual(rc, 0, out)
        r = self.results()["vrai-claude"]
        self.assertEqual(r["statut"], "saute", out)
        self.assertIn("(import)", r["raison"])

    def test_a_refused_token_says_what_claude_said(self):
        # First run with the real token (2026-10-14): "saute:connexion" alone, nothing to tell a
        # refused token from a missing login or a launcher bug.
        self.stub([constat(p, "contradiction") for p in terrain.PAIRES], refuse=True)
        rc, out = self.terrain("vrai-claude", "--home", self.home, "--json", self.json)
        self.assertEqual(rc, 1, out)
        r = self.results()["vrai-claude"]
        self.assertEqual((r["statut"], r["etape"]), ("echec", "relecture"))
        self.assertIn("saute:connexion (Failed to authenticate. API Error: 401 OAuth access token is invalid", r["raison"])
        self.assertIn("401", r["details"]["juge"]["detail"])
        self.assertNotIn("factice-pas-un-secret", json.dumps(r) + out)

    def test_the_tokens_shape_is_said_never_its_value(self):
        self.stub([constat(p, "contradiction") for p in terrain.PAIRES], refuse=True)
        self.env["CLAUDE_CODE_OAUTH_TOKEN"] = "sk-ant-oat01-factice-\n pas-un-secret\n"
        self.terrain("vrai-claude", "--home", self.home, "--json", self.json)
        r = self.results()["vrai-claude"]
        self.assertEqual(r["details"]["jeton"],
                         {"longueur": len("sk-ant-oat01-factice-pas-un-secret"), "prefixe_setup_token": True,
                          "blancs_retires": 3})
        self.assertNotIn("pas-un-secret", json.dumps(r))

    def test_an_annotation_on_a_decoy_fails(self):
        self.stub([constat(terrain.PAIRES[2], "contradiction"), constat(terrain.LEURRES[0], "contradiction")])
        rc, out = self.terrain("vrai-claude", "--home", self.home, "--json", self.json)
        self.assertEqual(rc, 1, out)
        r = self.results()["vrai-claude"]
        self.assertEqual((r["statut"], r["etape"]), ("echec", "mesure"))
        self.assertIn("annotation fausse : C1-", r["raison"])


@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "the guard runs on the Linux runner, in bash")
class RefGuard(unittest.TestCase):
    """.github/ci/terrain-ref.sh: what a run started by hand may test."""

    def git(self, cwd, *args):
        env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.path.join(self.tmp, "gitconfig"),
                   GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        return subprocess.run(["git", "-C", cwd] + list(args), env=env, check=True,
                              capture_output=True).stdout.decode().strip()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="terrain-ref-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        origin, self.clone = os.path.join(self.tmp, "origin"), os.path.join(self.tmp, "clone")
        os.makedirs(origin)
        self.git(origin, "init", "-q", "-b", "master")
        self.git(origin, "commit", "-q", "--allow-empty", "-m", "one")
        self.git(origin, "tag", "v0.2.0")
        self.master = self.git(origin, "rev-parse", "HEAD")
        self.git(origin, "checkout", "-q", "-b", "feat/x")
        self.git(origin, "commit", "-q", "--allow-empty", "-m", "two")
        self.feat = self.git(origin, "rev-parse", "HEAD")
        # A fork's pull request: its commit is reachable through refs/pull/1/head only.
        self.git(origin, "checkout", "-q", "--detach", "master")
        self.git(origin, "commit", "-q", "--allow-empty", "-m", "fork")
        self.fork = self.git(origin, "rev-parse", "HEAD")
        self.git(origin, "update-ref", "refs/pull/1/head", self.fork)
        self.git(origin, "checkout", "-q", "master")
        self.git(self.tmp, "clone", "-q", origin, self.clone)
        self.git(self.clone, "fetch", "-q", "origin", "refs/pull/1/head")   # the object is here now

    def guard(self, ref):
        out = os.path.join(self.tmp, "github-output")
        if os.path.exists(out):
            os.remove(out)
        p = subprocess.run(["bash", REF_GUARD, ref], cwd=self.clone, capture_output=True,
                           env=dict(os.environ, GITHUB_OUTPUT=out))
        said = p.stdout.decode() + p.stderr.decode()
        if not os.path.exists(out):
            return p.returncode, None, said
        with open(out, encoding="utf-8") as f:
            return p.returncode, f.read().strip(), said

    def test_a_branch_a_tag_or_a_commit_on_a_branch(self):
        for ref, sha in (("master", self.master), ("feat/x", self.feat), ("v0.2.0", self.master),
                         (self.feat, self.feat)):
            with self.subTest(ref=ref):
                self.assertEqual(self.guard(ref)[:2], (0, "sha=" + sha))

    def test_a_forks_commit_or_anything_else_is_refused(self):
        for ref in ("refs/pull/1/head", "refs/pull/1/merge", self.fork, "pull/1/head", "-x", "--upload-pack=x",
                    "master..feat/x", "feat x", "", "inconnue", self.master[:12], "refs/heads/master", "/master"):
            with self.subTest(ref=ref):
                rc, out, said = self.guard(ref)
                self.assertEqual((rc, out), (1, None), said)
                self.assertIn("::error::terrain: ref refused", said)


def workflow(path=WORKFLOW):
    """A workflow as data (read by ruby's YAML: `on` comes back as the key "true")."""
    p = subprocess.run(["ruby", "-ryaml", "-rjson", "-e", "puts JSON.dump(YAML.safe_load(File.read(ARGV[0])))",
                        path], capture_output=True, check=True)
    return json.loads(p.stdout.decode("utf-8"))


@unittest.skipUnless(shutil.which("ruby"), "terrain.yml is read with ruby's YAML (the macOS runner has it)")
class Workflow(unittest.TestCase):
    """What terrain.yml promises about the token and the tested commit, checked on the file itself."""

    def setUp(self):
        self.wf = workflow()
        self.jobs = self.wf["jobs"]

    def test_the_token_reaches_one_step_of_the_claude_job_on_master_only(self):
        for name, job in self.jobs.items():
            if name != "claude":
                self.assertNotIn(TOKEN, json.dumps(job), name)
        claude = self.jobs["claude"]
        holders = [st for st in claude["steps"] if TOKEN in json.dumps(st)]
        self.assertEqual(len(holders), 1)
        self.assertEqual(list(holders[0]["env"]), ["CLAUDE_CODE_OAUTH_TOKEN"])
        self.assertIn("env.TERRAIN_JETON == 'master' &&", holders[0]["env"]["CLAUDE_CODE_OAUTH_TOKEN"])
        master = "github.ref == 'refs/heads/master' && (inputs.ref || 'master') == 'master'"
        self.assertIn(master, claude["env"]["TERRAIN_JETON"])
        self.assertIn(master, claude["environment"])
        self.assertIn("'terrain-claude'", claude["environment"])
        # Nothing of the kit is installed before it on that VM: Anthropic's installer only.
        text = json.dumps(claude["steps"])
        for kit in ("./install.sh", "install.ps1\"", "terrain-install", "gbrain", "terrain.py installation"):
            self.assertNotIn(kit, text)

    def test_every_tested_commit_comes_through_the_guard(self):
        ref = self.jobs["ref"]
        self.assertIn(".github/ci/terrain-ref.sh", json.dumps(ref["steps"]))
        own = [st for st in ref["steps"] if str(st.get("uses", "")).startswith("actions/checkout@")]
        self.assertEqual(len(own), 1)
        self.assertNotIn("ref", own[0].get("with", {}), "the guard is the workflow's own code")
        self.assertEqual(own[0]["with"]["fetch-depth"], 0)
        for name, job in self.jobs.items():
            if name in ("ref", "rapport"):
                continue
            self.assertIn("ref", job["needs"] if isinstance(job["needs"], list) else [job["needs"]], name)
            for st in job["steps"]:
                if str(st.get("uses", "")).startswith("actions/checkout@"):
                    self.assertEqual(st["with"]["ref"], "${{ needs.ref.outputs.sha }}", name)
            self.assertEqual(job["env"]["TERRAIN_SHA"], "${{ needs.ref.outputs.sha }}", name)

    def test_a_run_started_by_hand_tests_its_own_branch(self):
        on = self.wf["true"]
        self.assertEqual(sorted(on), ["schedule", "workflow_dispatch"], "nothing a stranger can trigger")
        self.assertEqual(on["workflow_dispatch"]["inputs"]["ref"]["default"], "")
        self.assertEqual(self.wf["env"]["TERRAIN_REF"], "${{ inputs.ref || github.ref_name }}")
        self.assertTrue(terrain.REPRO_VM.startswith("gh workflow run terrain.yml --ref <branche>"))
        group = self.wf["concurrency"]["group"]
        self.assertIn("github.event_name", group)
        self.assertIn("inputs.ref || github.ref_name", group)


    def test_a_job_has_time_for_every_step_it_runs(self):
        # A job cut by its own timeout kills a scenario before it records: the steps' budgets fit in it.
        for name, job in self.jobs.items():
            paths = (job.get("strategy") or {}).get("matrix", {}).get("parcours") or [None]
            for path in paths:
                steps = [st for st in job["steps"] if path is None or "matrix.parcours" not in st.get("if", "")
                         or "matrix.parcours == '%s'" % path in st["if"]]
                budget = sum(st.get("timeout-minutes", 0) for st in steps)
                if budget:
                    self.assertGreaterEqual(job["timeout-minutes"], budget + 10, "%s (%s)" % (name, path))

    def test_the_report_knows_every_job_and_every_path(self):
        rapport = self.jobs["rapport"]
        self.assertEqual(sorted(rapport["needs"]), sorted(n for n in self.jobs if n != "rapport"))
        self.assertEqual(sorted(rapport["env"]["JOBS"].split(",")),
                         sorted("%s=${{ needs.%s.result }}" % (n, n) for n in terrain.JOBS))
        self.assertEqual(sorted(terrain.JOBS), sorted(n for n in self.jobs if n != "rapport"))
        want = sorted("%s-%s" % (o, pa) for pa in terrain.ATTENDUS for o in terrain.ATTENDUS_OS.get(pa, ("macos", "windows")))
        self.assertEqual(sorted(rapport["env"]["ATTENDUS"].split(",")), want)
        runs = json.dumps(rapport["steps"])
        self.assertEqual(runs.count('--jobs \\"$JOBS\\"'), 2, "rapport and issue both get the jobs' results")
        # Green again on a scheduled night: the issue is closed, not left open with a comment.
        self.assertIn('gh issue close \\"$open\\"', runs)

    def test_the_installers_install_ps1_pins_are_checked_every_night(self):
        job = self.jobs["epingles"]
        runs = [st for st in job["steps"] if "run" in st]
        self.assertEqual(len(runs), 1)
        self.assertIn("python3 -I .github/ci/epingles.py", runs[0]["run"])
        # Releases read only: GitHub's API with the read-only token, in that step alone; python.org without one.
        self.assertEqual(runs[0]["env"], {"GH_TOKEN": "${{ github.token }}"})
        self.assertEqual([st for st in job["steps"] if "github.token" in json.dumps(st)], runs)
        self.assertNotIn("permissions", job)
        self.assertEqual(self.wf["permissions"], {"contents": "read"})


    def test_a_fresh_windows_has_no_python_in_both_workflows(self):
        # One description of a fresh PC (.github/ci/poste-neuf.ps1), used by both installs: the
        # terrain's nightly install exercises winget's Python too, and the two cannot drift apart.
        tests = workflow(WORKFLOW.replace("terrain.yml", "test.yml"))["jobs"]["windows"]["steps"]
        fresh = [st for st in tests if "Fresh install" in st.get("name", "")]
        terrain_fresh = [st for st in self.jobs["windows"]["steps"] if st.get("id") == "installeur"]
        for st in fresh + terrain_fresh:
            self.assertTrue(st["run"].startswith(". .github/ci/poste-neuf.ps1\n"), st["name"])
        self.assertEqual((len(fresh), len(terrain_fresh)), (1, 1))
        self.assertNotIn("hostedtoolcache", json.dumps(tests), "a second copy of the fresh PC in test.yml")

    def test_windows_starts_without_git_where_the_installer_brings_it(self):
        # The fresh install: TERRAIN_SANS_GIT set before anything runs (the harness then
        # wants the proof, and fails without it); the upgrade keeps the runner's Git (v0.2.0's own).
        proof = '"TERRAIN_SANS_GIT=$env:RUNNER_TEMP\\sans-git.json"'
        first = self.jobs["windows"]["steps"][0]["run"]
        self.assertIn("if ($env:PARCOURS -eq 'neuf') {\n  " + proof, first)
        for name, job in self.jobs.items():
            if name != "windows":
                self.assertNotIn("TERRAIN_SANS_GIT", json.dumps(job), name)
        # windows neuf: terrain-install.ps1 zips the tested sources with git, then takes Git away, then installs.
        with open(os.path.join(os.path.dirname(os.path.dirname(WORKFLOW)), "ci", "terrain-install.ps1"), encoding="utf-8") as f:
            install = f.read()
        order = [install.index(s) for s in ("git archive", "sans-git.ps1') -Preuve $env:TERRAIN_SANS_GIT", "irm https://", "Invoke-Expression")]
        self.assertEqual(order, sorted(order))
        steps = self.jobs["windows"]["steps"]
        names = [st.get("name", "") for st in steps]
        harness = names.index("Git for the harness (the one the installer brought)")
        self.assertLess(names.index("Fresh install (irm | iex), no Python but the Store stub, no Git"), harness)
        self.assertLess(harness, next(i for i, st in enumerate(steps) if "terrain.py nuits" in st.get("run", "")))
        self.assertIn("matrix.parcours == 'neuf'", steps[harness]["if"])
        self.assertIn("GITHUB_PATH", steps[harness]["run"])


class WindowsWithoutGit(unittest.TestCase):
    """Windows starts without Git (.github/ci/sans-git.ps1): the proof the harness reads again probe by
    probe, and install.ps1's journal line for each winget attempt."""

    CI = os.path.join(HERE, "..", "..", ".github", "ci")

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="terrain-sans-git-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def proof(self, **change):
        p = {"absent": True, "fin_epoch": 1760000000, "sondes": {k: [] for k in terrain.SONDES_GIT},
             "nouveau_processus": {"get_command": [], "where": [], "cmd_git_code": 9009},
             "desinstalle": [{"dossier": "C:\\Program Files\\Git", "version": "2.55.0.5", "code": 0, "secondes": 14}],
             "winget": {"chemin": "C:\\Users\\r\\AppData\\Local\\Microsoft\\WindowsApps\\winget.exe", "version": "v1.11.430"}}
        for k, v in change.items():
            p[k] = v
        path = os.path.join(self.tmp, "sans-git.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(p, f)
        return path

    def read(self, path):
        return terrain.preuve_sans_git(terrain.Etapes(), path)

    def refused(self, path, why):
        with self.assertRaises(terrain.Echec) as cm:
            self.read(path)
        self.assertIn(why, str(cm.exception))

    def test_the_proof_is_read_again_probe_by_probe(self):
        self.assertEqual(self.read(self.proof())["winget"]["version"], "v1.11.430")
        for k in terrain.SONDES_GIT:
            with self.subTest(sonde=k):
                # Its summary says absent: never trusted, each probe is read.
                sondes = dict({s: [] for s in terrain.SONDES_GIT}, **{k: ["C:\\Program Files\\Git\\cmd\\git.exe"]})
                self.refused(self.proof(sondes=sondes), "Git était encore trouvable avant l'installation : %s : C:\\Program" % k)
        sondes = {s: [] for s in terrain.SONDES_GIT if s != "app_paths"}
        self.refused(self.proof(sondes=sondes), "la preuve ne dit pas tout : sonde(s) app_paths absente(s)")
        self.refused(self.proof(nouveau_processus={"get_command": [], "where": ["C:\\Git\\cmd\\git.exe"], "cmd_git_code": 9009}),
                     "un nouveau processus : C:\\Git\\cmd\\git.exe")
        self.refused(self.proof(nouveau_processus={"get_command": [], "where": [], "cmd_git_code": 0}),
                     "un nouveau processus : git --version")
        self.refused(self.proof(nouveau_processus={"get_command": [], "where": []}), "ce qu'un nouveau processus trouvait")
        # Its output unread, its probes are empty: never taken for « nothing found ».
        self.refused(self.proof(nouveau_processus={"get_command": [], "where": [], "cmd_git_code": 9009,
                                                   "illisible": "powershell.exe : Access denied"}),
                     "ce qu'un nouveau processus trouvait : sa sortie est illisible (powershell.exe : Access denied)")
        self.refused(self.proof(nouveau_processus={"get_command": [], "where": [], "cmd_git_code": 9009, "illisible": ""}),
                     "sa sortie est illisible ()")
        self.refused(self.proof(desinstalle=[{"dossier": "C:\\Program Files\\Git", "code": 1}]),
                     "le désinstalleur de Git a échoué : C:\\Program Files\\Git (code 1)")
        self.refused(self.proof(winget=None), "pas de winget sur la VM")
        self.refused(self.proof(fin_epoch=None), "quand Git a été retiré")
        self.refused(os.path.join(self.tmp, "absente.json"), "pas de preuve que Git était absent")
        self.refused(None, "TERRAIN_SANS_GIT absent")

    def test_sans_git_ps1_writes_every_probe_the_harness_reads(self):
        with open(os.path.join(self.CI, "sans-git.ps1"), "rb") as f:
            src = f.read()
        self.assertEqual([i for i, c in enumerate(src) if c > 0x7f][:3], [], "Windows PowerShell 5.1 reads it as ANSI")
        text = src.decode("ascii")
        block = text[text.index("$sondes = [ordered]@{"):]
        block = block[:block.index("\n}\n")]
        self.assertEqual(re.findall(r"^    ([a-z_]+) +=", block, re.M), list(terrain.SONDES_GIT))
        for key in ("nouveau_processus", "cmd_git_code", "fin_epoch", "desinstalle", "winget"):
            self.assertIn(key, text)
        self.assertIn("'/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'", text)
        self.assertIn('throw "Git est encore trouvable', text)

    def test_claude_s_bash_is_read_from_its_debug_log(self):
        bash = "C:\\Program Files\\Git\\bin\\bash.exe"
        debug = '2026-10-15T22:47:01.120Z [DEBUG] Starting\n2026-10-15T22:47:01.124Z [DEBUG] Using bash path: "%s"\n' % bash
        self.assertEqual(terrain.bash_de_claude(terrain.Etapes(), debug, "Not logged in · Please run /login"), bash)

        def refused(debug, dit, why):
            with self.assertRaises(terrain.Echec) as cm:
                terrain.bash_de_claude(terrain.Etapes(), debug, dit)
            self.assertIn(why, str(cm.exception))
        # No Git Bash, in its words: the debug log's (2.1), or what it printed before stopping.
        refused("x\n2026-10-15T22:47:01.124Z [DEBUG] Git Bash not found; BashTool will be unavailable\ny\n", "Not logged in",
                "Claude Code ne trouve pas Git Bash ; il dit : « 2026-10-15T22:47:01.124Z [DEBUG] Git Bash not found; "
                "BashTool will be unavailable »")
        refused("", "Claude Code on Windows requires git-bash (https://git-scm.com/downloads/win).",
                "Claude Code ne trouve pas Git Bash ; il dit : « Claude Code on Windows requires git-bash")
        refused("", "Claude Code on Windows requires either Git for Windows (for bash) or PowerShell. Install one of:\n"
                "  - Git for Windows: https://git-scm.com/downloads/win\n  - PowerShell 7: https://aka.ms/powershell\n"
                "Or set CLAUDE_CODE_GIT_BASH_PATH to your bash.exe location.",
                "il dit : « Claude Code on Windows requires either Git for Windows (for bash) or PowerShell.")
        # Neither: its debug log changed, not Git Bash gone.
        refused("[DEBUG] a\n\n[DEBUG] Shell: C:\\Program Files\\Git\\bin\\bash.exe\n", "Not logged in",
                "format du journal de débogage de Claude Code changé : ni « Using bash path » ni « Git Bash not found » ; "
                "il dit : « Not logged in » ; fin du journal : [DEBUG] a | [DEBUG] Shell: C:\\Program Files")
        refused("", "(pas de réponse en 180 s)", "fin du journal : (vide)")
        # Only its last line goes in the reason.
        refused("", "Welcome\n\nNot logged in · Please run /login\n", "il dit : « Not logged in · Please run /login » ;")

    def test_install_ps1_notes_each_winget_attempt_in_its_journal(self):
        with open(os.path.join(HERE, "..", "..", "install.ps1"), encoding="utf-8") as f:
            ps1 = f.read()
        self.assertIn('Note-Winget "> winget $($a -join \' \')`r`nwinget : code $code"', ps1)
        self.assertIn('if ($script:LogOpen) { Add-Content -LiteralPath $LOG -Value "`r`n$t" -Encoding utf8 }', ps1)
        # The journal opens once the choice of agents is accepted (a refused one leaves nothing in it), with
        # Python's attempts kept until then, and before Git's; or before Python's failure stops the install.
        opener = ps1[ps1.index("function Open-Log {"):]
        opener = opener[:opener.index("\n}\n")]
        self.assertIn('install =====" -Encoding utf8', opener)
        self.assertIn("foreach ($n in $script:WingetNotes) { Note-Winget $n }", opener)
        order = [ps1.index(s) for s in ("function Open-Log {", 'Install-Missing "Python" "Python.Python.3.12"',
                                        'if (-not $Py) { Open-Log; Fail "Python introuvable.', "# <<< agents", "\nOpen-Log\n",
                                        'Install-Missing "Git" "Git.Git"')]
        self.assertEqual(order, sorted(order))
        # The lines the harness reads when winget could not (WINGET_SOURCE_MAJ, WINGET_SANS_GIT, OFFICIEL_GIT, VOIE_GIT).
        for line in ('Note-Winget "> winget absent : $label non installe par winget"',
                     'Note-Winget "> winget : sa source est en panne, $label non installe par winget"',
                     '$null = Invoke-Winget @("source", "update", "--name", "winget")',
                     'Note-Winget "> installeur officiel : $Label $($o.Version) ($arch) $url`r`ninstalleur officiel : $end"',
                     '$end = "code $($p.ExitCode)"',
                     '$end = "empreinte SHA-256 $hex, attendue $sha : rien n\'est lance"',
                     'Note-Winget "> $Label : $(if (-not $p) { \'absent\' } elseif ($via) { "$p ($via)" } else { $p })"',
                     '$via = if (Official-Install $Label) { "installeur officiel" } else { "" }'):
            self.assertIn(line, ps1)
        codes = re.search(r"^\$WINGET_SOURCE_CODES = @\(([-0-9, ]+)\)$", ps1, re.M).group(1)
        self.assertEqual(sorted(int(c) for c in codes.split(",")), sorted(terrain.SOURCE_WINGET))
        args = "install -e --id Git.Git --source winget --silent --accept-package-agreements --accept-source-agreements"
        log = "\r\n===== 2026-10-15 01:20:00 install =====\r\n\r\n> winget %s --scope user\r\nwinget : code -1978335216\r\n" \
              "\r\n> winget %s\r\nwinget : code 0\r\n\r\n> winget install -e --id Python.Python.3.12 x\r\nwinget : code 0\r\n" % (args, args)
        found = [(m.group("args").endswith("--scope user"), m.group("code")) for m in terrain.WINGET_GIT.finditer(log)]
        self.assertEqual(found, [(True, "-1978335216"), (False, "0")])

    def test_winget_left_out_for_its_company_s_policy_or_because_it_does_not_start_is_said(self):
        with open(os.path.join(HERE, "..", "..", "install.ps1"), encoding="utf-8") as f:
            ps1 = f.read()
        for line in ('Note-Winget "> winget : bloque par la politique de l\'entreprise, $label non installe par winget"',
                     'Note-Winget "> winget : il ne demarre pas, $label non installe par winget"'):
            self.assertIn(line, ps1)
        codes = re.search(r"^\$WINGET_POLICY_CODES = @\(([-0-9, ]+)\)$", ps1, re.M)
        self.assertTrue(codes, "install.ps1 has no $WINGET_POLICY_CODES")
        self.assertEqual(sorted(int(c) for c in codes.group(1).split(",")), sorted(terrain.POLICY_WINGET))
        args = "install -e --id Git.Git --source winget --silent --accept-package-agreements --accept-source-agreements --scope user"
        for code, said in ((-1978335174, "-1978335174 (0x8A15003A, bloqué par la politique de l'entreprise)"),
                           (-1978334961, "-1978334961 (0x8A15010F, installation bloquée par la politique de l'entreprise)")):
            log = "\r\n> winget %s\r\nwinget : code %d\r\n\r\n> Git : absent\r\n" % (args, code)
            self.assertEqual(terrain.chemin_git(log), "winget --scope user : code " + said)
        for dit in ("winget : bloque par la politique de l'entreprise, Git non installe par winget",
                    "winget : il ne demarre pas, Git non installe par winget"):
            self.assertEqual(terrain.chemin_git("\r\n> %s\r\n\r\n> Git : absent\r\n" % dit), dit)

    def broken_winget_log(self, home, end):
        """install.log as install.ps1 writes it when winget's source does not open (2026-10-22): Python's attempt,
        the source updated, one more try, then Git without winget, through its official installer."""
        (home / ".brain-in-a-box").mkdir(parents=True, exist_ok=True)
        py = "install -e --id Python.Python.3.12 --source winget --silent --accept-package-agreements --accept-source-agreements --scope user"
        url = "https://github.com/git-for-windows/git/releases/download/v2.56.0.windows.2/Git-2.56.0.2-64-bit.exe"
        log = ("\r\n> winget %s\r\nwinget : code -1978335217\r\n\r\n> winget source update --name winget\r\nwinget : code -1978335217\r\n"
               "\r\n> winget %s\r\nwinget : code -1978335217\r\n\r\n> installeur officiel : Python 3.14.8 (x64) https://www.python.org/x.exe"
               "\r\ninstalleur officiel : code 0\r\n\r\n> Python : C:\\py\\python.exe (installeur officiel)\r\n"
               "\r\n===== 2026-10-22 06:07:07 install =====\r\n"
               "\r\n> winget : sa source est en panne, Git non installe par winget\r\n"
               "\r\n> installeur officiel : Git 2.56.0.2 (x64) %s\r\n%s" % (py, py, url, end))
        # Bytes: in text mode, Windows would write each \r\n as \r\r\n.
        (home / ".brain-in-a-box" / "install.log").write_bytes(log.encode("utf-8"))

    def test_git_from_its_official_installer_when_winget_could_not(self):
        home = Path(self.tmp) / "home"
        git_dir = Path(tempfile.mkdtemp(dir=self.tmp)) / "cmd"
        git_dir.mkdir()
        exe = str(git_dir / "git.exe")

        def run(argv, **kw):
            return (0, "abc123\n") if "rev-list" in argv else (0, "brain init\n")

        def check(end):
            self.broken_winget_log(home, end)
            t = terrain.Etapes()
            with mock.patch.dict(os.environ, {terrain.SANS_GIT: self.proof()}), \
                    mock.patch.object(terrain, "git_de_session", lambda t: (exe, "git version 2.56.0.windows.2", {})), \
                    mock.patch.object(terrain, "check_git_bash", lambda *a: None), \
                    mock.patch.object(terrain, "run", run):
                terrain.check_git(t, types.SimpleNamespace(home=home, parcours="neuf"))
            return t.details["git"]
        git = check("installeur officiel : code 0\r\n\r\n> Git : %s (installeur officiel)\r\n" % exe)
        self.assertEqual(git["voie"], "installeur officiel")
        self.assertTrue(git["resume"].startswith("Git absent au départ, installé par son installeur officiel (Git 2.56.0.2 (x64) : "
                                                 "code 0 ; avant lui : winget absent ou en panne) dans "), git["resume"])
        # Not installed: the reason says each way, in order, winget's codes in words.
        for end, why in (("installeur officiel : empreinte SHA-256 %s, attendue %s : rien n'est lance\r\n\r\n> Git : absent\r\n"
                          % ("1" * 64, "2" * 64), "installeur officiel de Git 2.56.0.2 (x64) : empreinte SHA-256 1111"),
                         ("installeur officiel : code 1603\r\n\r\n> Git : absent\r\n", "(x64) : code 1603")):
            with self.assertRaises(terrain.Echec) as cm:
                check(end)
            self.assertIn("l'installeur n'a pas installé Git : winget source update : code -1978335217 (0x8A15000F, source de "
                          "winget en panne : données de la source manquantes) ; winget : sa source est en panne, Git non installe par "
                          "winget ; installeur officiel de Git", str(cm.exception))
            self.assertIn(why, str(cm.exception))

    def test_the_nights_without_git_say_so_and_why(self):
        # The night of 2026-10-22: no Git after the install, the trapped vault could not be made (FileNotFoundError).
        home = Path(self.tmp) / "home"
        self.broken_winget_log(home, "installeur officiel : telechargement impossible : no network\r\n\r\n> Git : absent\r\n")
        empty = Path(self.tmp) / "vide"
        empty.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            with self.assertRaises(terrain.Echec) as cm:
                terrain.nuits(terrain.Etapes(), types.SimpleNamespace(home=home, vm=False, parcours="neuf"))
        why = str(cm.exception)
        self.assertTrue(why.startswith("git introuvable : le coffre piégé est un dépôt git, les nuits ne se jouent pas sans lui ; "
                                       "l'installation : winget source update : code -1978335217 (0x8A15000F, source de winget en panne : "
                                       "données de la source manquantes) ; winget : sa source"), why)
        self.assertTrue(why.endswith("; winget : sa source est en panne, Git non installe par winget ; installeur officiel de Git "
                                     "2.56.0.2 (x64) : telechargement impossible : no network"), why)

    def test_a_fresh_windows_install_checks_git_first(self):
        called = []

        def check_git(t, opts):
            called.append(opts.parcours)
            raise terrain.Echec("vu")
        home = Path(self.tmp)
        with mock.patch.object(terrain, "WINDOWS", True), mock.patch.object(terrain, "check_git", check_git):
            for parcours, fresh in (("neuf", True), ("montee", False), ("montee", True)):
                with self.assertRaises(terrain.Echec):
                    terrain.check_install(terrain.Etapes(), types.SimpleNamespace(home=home, parcours=parcours), fresh=fresh)
        self.assertEqual(called, ["neuf"])


class MergeGuard(unittest.TestCase):
    """.github/ci/terrain-garde.sh: the check that keeps the agent's merges out of the maintainer's paths."""

    ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
    REPO, SHA = "BrainInBox/brain-in-a-box", "f" * 40

    def garde(self, files, head="claude/terrain-m1", repo=REPO, script=(MERGE_GUARD,)):
        tmp = tempfile.mkdtemp(prefix="terrain-garde-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.posted = os.path.join(tmp, "posted")
        # (name, previous name, deletions[, status]): GitHub's status, "modified" when not given.
        rows = "".join("%s\t%s\t%d\t%s\n" % (f[0], f[1] or "-", f[2], f[3] if len(f) > 3 else "modified") for f in files)
        with open(os.path.join(tmp, "rows"), "w", encoding="utf-8", newline="") as f:
            f.write(rows)
        # A stand-in for gh: prints the rows the real `gh api --jq ... @tsv` would (no file: GitHub does not
        # answer), and keeps what is posted.
        with open(os.path.join(tmp, "gh"), "w", encoding="utf-8", newline="") as f:
            f.write('#!/bin/sh\ncd "%s"\ncase "$2" in\n'
                    '  repos/%s/compare/master...%s) [ -s rows ] && cat rows ;;\n'
                    '  repos/%s/check-runs) printf "%%s\\n" "$@" > posted ;;\n'
                    '  *) false ;;\nesac\n' % (tmp, self.REPO, self.SHA, self.REPO))
        os.chmod(os.path.join(tmp, "gh"), 0o755)
        env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"], HEAD_SHA=self.SHA, HEAD_REF=head,
                   HEAD_REPO=repo, GITHUB_REPOSITORY=self.REPO)
        p = subprocess.run(["bash", *script], cwd=self.ROOT, env=env, capture_output=True)
        return p.returncode, p.stdout.decode() + p.stderr.decode()

    @unittest.skipIf(sys.platform == "win32", "the check runs on ubuntu-latest")
    def test_a_fix_of_a_hook_with_a_new_test_passes(self):
        rc, said = self.garde([("engine/hooks/session-recap.py", "", 3), ("engine/tests/test_session_recap.py", "", 0),
                               ("engine/tests/test_nouveau.py", "", 0, "added"), ("docs/terrain-bugs.md", "", 0),
                               ("engine/tests/fake_claude.py", "", 0)])
        self.assertEqual(rc, 0, said)

    @unittest.skipIf(sys.platform == "win32", "the check runs on ubuntu-latest")
    def test_a_new_module_beside_the_tests_goes_red(self):
        # engine/tests/uuid.py would be the uuid of whatever puts engine/tests on its path.
        for files in ([("engine/tests/uuid.py", "", 0, "added")], [("engine/tests/uuid/__init__.py", "", 0, "added")],
                      [("engine/tests/textwrap.py", "engine/tests/test_x.py", 0, "renamed")]):
            with self.subTest(files=files):
                rc, said = self.garde(files)
                self.assertEqual(rc, 1, said)
                self.assertIn("is a new module beside the tests", said)

    @unittest.skipIf(sys.platform == "win32", "the check runs on ubuntu-latest")
    def test_the_maintainers_paths_or_a_weakened_test_go_red(self):
        for files in ([("install.ps1", "", 1)], [(".github/workflows/terrain.yml", "", 0)],
                      [("engine/nightly/gbrain-nightly.sh", "", 0)], [("engine/hooks/_redact.py", "", 2)],
                      [("engine/hooks/controle.py", "", 1)], [("vault-skeleton/CLAUDE.md", "", 0)],
                      [("docs/terrain-agent.md", "", 1)], [("engine/hooks/x.py", "engine/hooks/_headless_claude.py", 0)],
                      [("engine/tests/test_controle.py", "", 1)], [("test-hooks.sh", "", 4)],
                      [("docs/%d.md" % i, "", 0) for i in range(300)]):
            with self.subTest(files=files[:1]):
                rc, said = self.garde(files)
                self.assertEqual(rc, 1, said)
                self.assertRegex(said, "maintainer('s to)? review")

    @unittest.skipIf(sys.platform == "win32", "the check runs on ubuntu-latest")
    def test_other_branches_pass_and_a_forks_agent_branch_fails(self):
        self.assertEqual(self.garde([("install.ps1", "", 9)], head="feat/x")[0], 0)
        rc, said = self.garde([("README.md", "", 0)], repo="someone/brain-in-a-box")
        self.assertEqual(rc, 1, said)

    @unittest.skipIf(sys.platform == "win32", "the check runs on ubuntu-latest")
    def test_the_verdict_is_posted_on_the_judged_commit(self):
        with open(GUARD_WORKFLOW, encoding="utf-8") as f:
            step = textwrap.dedent(f.read().split("run: |\n", 1)[1])
        for files, conclusion, why in (([("README.md", "", 1)], "success", "nothing here is the maintainer's alone"),
                                       ([("install.sh", "", 1)], "failure", "install.sh is the maintainer's to review"),
                                       ([], "failure", "The script stopped without a word.")):   # GitHub does not answer
            with self.subTest(files=files):
                rc, said = self.garde(files, script=("-e", "-c", step))
                self.assertEqual(rc, 0, said)
                with open(self.posted, encoding="utf-8") as f:
                    posted = f.read()
                for arg in ("name=terrain-garde", "head_sha=" + self.SHA, "conclusion=" + conclusion):
                    self.assertIn("\n%s\n" % arg, posted)
                self.assertIn(why, posted)

    def test_the_check_judges_from_master_and_never_runs_the_pr(self):
        with open(GUARD_WORKFLOW, encoding="utf-8") as f:
            wf = f.read()
        # On pull_request, the pull request would bring its own judge.
        self.assertIn("\non:\n  workflow_run:\n    workflows: [tests]\n    types: [requested]\n\npermissions:", wf)
        self.assertNotIn("ref:", wf.split("actions/checkout@v4", 1)[1].split("- name:", 1)[0])
        self.assertIn("contents: read", wf)
        self.assertEqual(re.findall(r"\w+: write", wf), ["checks: write"])
        # Renamed, "tests" would start it no more.
        with open(WORKFLOW.replace("terrain.yml", "test.yml"), encoding="utf-8") as f:
            self.assertIn("name: tests\n\non:\n  pull_request:\n    branches: [master]\n", f.read())


class RepairAgentLimits(unittest.TestCase):
    """docs/terrain-agent.md's "Never merge these yourself" and .github/CODEOWNERS name the same paths."""

    ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))

    def owned(self):
        with open(os.path.join(self.ROOT, ".github", "CODEOWNERS"), encoding="utf-8") as f:
            lines = [l.split() for l in f if l.strip() and not l.startswith("#")]
        self.assertTrue(all(len(l) == 2 and l[0].startswith("/") and l[1].startswith("@") for l in lines), lines)
        return [l[0][1:] for l in lines]

    def listed(self):
        with open(os.path.join(self.ROOT, "docs", "terrain-agent.md"), encoding="utf-8") as f:
            text = f.read()
        section = text.split("## Never merge these yourself", 1)[1].split("\n## ", 1)[0]
        paths = []
        for token in re.findall(r"`([^`\s]+)`", section):
            token = token.rstrip("*")
            if token.strip("./") and os.path.exists(os.path.join(self.ROOT, token)):
                paths.append(token)
        return paths

    def test_every_path_the_agent_must_not_merge_has_an_owner(self):
        owned, listed = self.owned(), self.listed()
        self.assertGreaterEqual(len(listed), 10)
        for path in listed:
            self.assertTrue(any(path == o or (o.endswith("/") and (path + "/").startswith(o)) for o in owned),
                            "%s is listed in terrain-agent.md, not in CODEOWNERS" % path)
        for o in owned:
            self.assertTrue(os.path.exists(os.path.join(self.ROOT, o)), "CODEOWNERS names %s, which is gone" % o)
            self.assertTrue(any(p == o or p.startswith(o) for p in listed),
                            "CODEOWNERS names %s, terrain-agent.md does not" % o)
        for must in ("install.ps1", "install.sh", "engine/nightly/", "engine/tests/terrain.py",
                     "engine/tests/vault_piege.py", "docs/terrain-agent.md", ".github/"):
            self.assertIn(must, owned)


    def test_every_file_the_token_job_loads_beside_the_harness_has_an_owner(self):
        # terrain.py runs with CLAUDE_CODE_OAUTH_TOKEN in the job `claude`: each module of engine/tests it loads
        # (voisin, _voisin, spec_from_file_location), and each one these load, runs there too. A PR of the agent
        # that only adds code to one of them keeps terrain-garde green: it must wait for the maintainer, as
        # terrain.py's.
        tests = os.path.join(self.ROOT, "engine", "tests")
        owned, todo, seen = self.owned(), ["terrain.py"], set()
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            with open(os.path.join(tests, name), encoding="utf-8") as f:
                text = f.read()
            loaded = re.findall(r"\b_?voisin\(\"(\w+)\"\)|spec_from_file_location\(\"(\w+)\"", text)
            todo += [m + ".py" for m in map("".join, loaded) if os.path.isfile(os.path.join(tests, m + ".py"))]
        self.assertLessEqual({"terrain.py", "vault_piege.py", "import_fixtures.py"}, seen)
        for name in sorted(seen):
            self.assertIn("engine/tests/" + name, owned, name + " runs in the job that holds the token")


class Imports(unittest.TestCase):
    def test_no_file_beside_the_harness_stands_for_the_standard_library(self):
        # The job `claude` runs terrain.py with the token in its environment: a uuid.py or a
        # textwrap.py dropped in engine/tests must never run in place of the standard library's.
        tmp = tempfile.mkdtemp(prefix="terrain-imports-")
        self.addCleanup(shutil.rmtree, tmp, True)
        tests = os.path.join(tmp, "engine", "tests")
        os.makedirs(tests)
        for name in ("terrain.py", "vault_piege.py", "import_fixtures.py"):
            shutil.copy(os.path.join(HERE, name), tests)
        marks = os.path.join(tmp, "ran")
        for name in ("uuid", "textwrap", "urllib", "unicodedata", "hashlib", "argparse", "json", "pwd", "winreg", "base64",
                     "secrets", "struct", "zlib"):
            with open(os.path.join(tests, name + ".py"), "w", encoding="utf-8") as f:
                f.write("open(%r, 'a').write(%r)\n" % (marks, name + " "))
        p = subprocess.run([sys.executable, "-I", os.path.join(tests, "terrain.py"), "rapport"], capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        self.assertFalse(os.path.exists(marks), "ran in place of the standard library: " + (
            open(marks).read() if os.path.exists(marks) else ""))


class Score(unittest.TestCase):
    def test_points_and_annotations(self):
        old, new = terrain.PAIRES[3][0], terrain.PAIRES[3][4]
        j = {"actions": [{"id": "C1-1", "type": "C1", "statut": "fait", "chemins": [old],
                          "resume": {"new": os.path.basename(new)[:-3]}},
                         {"id": "C1-2", "type": "C1", "statut": "fait", "chemins": [new],
                          "resume": {"new": os.path.basename(old)[:-3]}}],
             "points": [{"code": "juge_contradiction", "chemin": terrain.PAIRES[4][4]},
                        {"code": "juge_contradiction", "chemin": terrain.LEURRES[1][0]},
                        {"code": "juge_proche_doublon", "chemin": terrain.LEURRES[2][0]}]}
        s = terrain.score(j)
        self.assertEqual((s["trouvees"], s["constats"], s["justes"], s["annotations_fausses"]), (2, 4, 2, ["C1-2"]))
        self.assertEqual(terrain.score({})["precision"], None)


class Reports(Sandbox):
    def write(self, name, data):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return path

    def files(self):
        leak = "password: " + "hunter2-ci-" + "canari"
        a = self.write("a.json", {"os": "windows", "parcours": "neuf", "ref": "ab" * 20, "scenarios": [
            {"scenario": "nuits", "statut": "echec", "etape": "nuit-2", "raison": "la note dit « %s »" % leak,
             "reproduire": "rm -rf /"},
            {"scenario": "vrai-claude", "statut": "saute", "etape": None, "raison": "pas de jeton"},
            {"scenario": "inventé", "statut": "echec", "etape": "`$(touch x)`", "raison": "x"}]})
        b = self.write("b.json", {"os": "macos", "parcours": "neuf", "scenarios": [
            {"scenario": "installation", "statut": "ok", "etape": "planificateur", "raison": "conforme"}]})
        return [a, b], leak

    def test_the_issue_holds_fixed_identifiers_only(self):
        files, leak = self.files()
        rc, out = self.terrain("issue", *files, "--attendus", "macos-neuf,windows-neuf,windows-montee",
                               "--run-url", "https://github.com/BrainInBox/brain-in-a-box/actions/runs/42",
                               "--date", "2026-10-15")
        self.assertEqual(rc, 0, out)
        self.assertIn("Terrain du 2026-10-15 : 7 échec(s).", out)
        self.assertIn("| windows | neuf | nuits | nuit-2 |", out)
        self.assertIn("| windows | neuf | ? | ? |", out)
        self.assertIn("| windows | neuf | installeur | absent |", out)
        self.assertIn("| macos | neuf | nuits | absent |", out)
        self.assertIn("| windows | montee | job | aucun-resultat |", out)
        self.assertIn("https://github.com/BrainInBox/brain-in-a-box/actions/runs/42", out)
        self.assertIn(terrain.REPRO["nuits"], out)
        for bad in (leak, "canari", "la note dit", "rm -rf", "touch", "inventé", "pas de jeton"):
            self.assertNotIn(bad, out)

    def green(self):
        return [self.write("n.json", {"os": "macos", "parcours": "neuf", "scenarios": [
                    {"scenario": s, "statut": "ok"} for s in terrain.ATTENDUS["neuf"]]}),
                self.write("c.json", {"os": "macos", "parcours": "claude", "scenarios": [
                    {"scenario": "vrai-claude", "statut": "saute"}]})]

    def test_a_green_night_gives_no_issue(self):
        rc, out = self.terrain("issue", *self.green(), "--attendus", "macos-neuf,macos-claude",
                               "--jobs", "ref=success,macos=success,claude=success", "--run-url", "javascript:alert(1)")
        self.assertEqual((rc, out.strip()), (0, ""))

    def test_nothing_missing_passes_for_green(self):
        # A step killed by its timeout, or a guard that refused to run, writes no row.
        only = self.write("o.json", {"os": "windows", "parcours": "montee", "scenarios": [
            {"scenario": "installeur-v0.2.0", "statut": "ok"}]})
        rc, out = self.terrain("issue", only, "--attendus", "windows-montee", "--date", "2026-10-15")
        self.assertIn("Terrain du 2026-10-15 : 3 échec(s).", out)
        for name in ("montee-avant", "installeur-montee", "montee"):
            self.assertIn("| windows | montee | %s | absent |" % name, out)
        # Every row there, yet the job did not succeed (an upload, a checkout...): said too.
        rc, out = self.terrain("issue", *self.green(), "--attendus", "macos-neuf,macos-claude",
                               "--jobs", "ref=success,macos=cancelled,claude=success,inconnu=failure,windows=bizarre")
        self.assertIn("1 échec(s)", out)
        self.assertIn("| macos | ? | job | macos-cancelled |", out)
        self.assertNotIn("inconnu", out)
        # A job whose own rows already say what failed gets no second row.
        rc, out = self.terrain("issue", only, "--attendus", "windows-montee", "--jobs", "windows=failure")
        self.assertNotIn("windows-failure", out)
        # The commit to test refused: nothing ran, every expected path says so.
        rc, out = self.terrain("issue", "--attendus", "macos-neuf,windows-claude", "--jobs",
                               "ref=failure,macos=skipped,claude=skipped")
        self.assertIn("| tous | ? | job | ref-failure |", out)
        self.assertIn("| macos | neuf | job | aucun-resultat |", out)
        self.assertIn("| windows | claude | job | aucun-resultat |", out)

    def test_linux_reinstalls_over_itself_and_nothing_missing_passes(self):
        # No earlier kit installs on Linux: its "reinstallation" path writes the rows of an upgrade.
        only = self.write("l.json", {"os": "linux", "parcours": "reinstallation", "scenarios": [
            {"scenario": "installeur", "statut": "ok"}]})
        rc, out = self.terrain("issue", only, "--attendus", "linux-reinstallation,linux-neuf", "--date", "2026-10-15")
        self.assertIn("Terrain du 2026-10-15 : 4 échec(s).", out)
        for name in ("montee-avant", "installeur-montee", "montee"):
            self.assertIn("| linux | reinstallation | %s | absent |" % name, out)
        self.assertIn("| linux | neuf | job | aucun-resultat |", out)
        # Every row green, yet the linux job did not succeed: said too.
        green = [self.write("ln.json", {"os": "linux", "parcours": "neuf", "scenarios": [
                     {"scenario": s, "statut": "ok"} for s in terrain.ATTENDUS["neuf"]]}),
                 self.write("lr.json", {"os": "linux", "parcours": "reinstallation", "scenarios": [
                     {"scenario": s, "statut": "ok"} for s in terrain.ATTENDUS["reinstallation"]]})]
        rc, out = self.terrain("issue", *green, "--attendus", "linux-neuf,linux-reinstallation",
                               "--jobs", "ref=success,linux=failure")
        self.assertIn("1 échec(s)", out)
        self.assertIn("| linux | ? | job | linux-failure |", out)

    def test_a_pin_of_install_ps1_left_behind_its_release_opens_the_issue(self):
        # The job epingles (.github/ci/epingles.py) writes no result file: red when Git for Windows or Python,
        # whose installers install.ps1 falls back on, has had a newer release out for 14 days.
        self.assertEqual(terrain.parse_jobs("ref=success,epingles=failure"), {"ref": "success", "epingles": "failure"})
        rc, out = self.terrain("issue", *self.green(), "--attendus", "macos-neuf,macos-claude", "--date", "2026-11-05",
                               "--jobs", "ref=success,macos=success,claude=success,epingles=failure")
        self.assertIn("Terrain du 2026-11-05 : 1 échec(s).", out)
        self.assertIn("| windows | ? | job | epingles-failure |", out)

    def test_the_summary_table(self):
        files, _ = self.files()
        rc, out = self.terrain("rapport", *files, "--attendus", "macos-neuf,macos-montee")
        self.assertEqual(rc, 0, out)
        self.assertIn("### Terrain windows · neuf · `abababababab`", out)
        self.assertIn("| nuits | ÉCHEC | nuit-2 |", out)
        self.assertIn("| vrai-claude | SAUTÉ |", out)
        self.assertIn("aucun résultat : job interrompu, annulé ou trop long", out)
        self.assertEqual(out.count("### Terrain"), 3)


SYSTEMCTL = """#!/bin/sh
case "$*" in
  *is-enabled*) cat "%(state)s/enabled" 2>/dev/null || echo disabled ;;
  *is-active*) cat "%(state)s/active" 2>/dev/null || echo inactive ;;
  *list-timers*) echo "NEXT LEFT LAST PASSED UNIT ACTIVATES" ;;
esac
"""
CRONTAB = """#!/bin/sh
[ -f "%(state)s/crontab" ] && exec cat "%(state)s/crontab"
echo "no crontab for tester" >&2; exit 1
"""


@unittest.skipUnless(os.name == "posix", "systemd and cron: Linux (stand-ins run on a Mac too)")
class LinuxScheduler(unittest.TestCase):
    """check_scheduler's Linux half, against stand-ins for systemctl and crontab."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="terrain-linux-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state, bin_ = os.path.join(self.tmp, "state"), os.path.join(self.tmp, "bin")
        os.makedirs(self.state)
        os.makedirs(bin_)
        for name, text in (("systemctl", SYSTEMCTL), ("crontab", CRONTAB)):
            with open(os.path.join(bin_, name), "w", encoding="utf-8") as f:
                f.write(text % {"state": self.state})
            os.chmod(os.path.join(bin_, name), 0o755)
        saved_path, saved_linger = os.environ["PATH"], terrain.LINGER_DIR
        os.environ["PATH"] = bin_ + os.pathsep + saved_path
        terrain.LINGER_DIR = Path(self.tmp) / "linger"
        self.addCleanup(setattr, terrain, "LINGER_DIR", saved_linger)
        self.addCleanup(os.environ.__setitem__, "PATH", saved_path)
        self.home = Path(self.tmp) / "home"
        self.units = self.home / ".config" / "systemd" / "user"

    def timers(self, enabled="enabled", active="active", linger=True):
        self.units.mkdir(parents=True)
        for f in sorted((Path(terrain.REPO) / "engine" / "nightly" / "systemd").iterdir()):
            shutil.copy(str(f), str(self.units / f.name))
        for name, value in (("enabled", enabled), ("active", active)):
            with open(os.path.join(self.state, name), "w") as f:
                f.write(value + "\n")
        if linger:
            terrain.LINGER_DIR.mkdir()
            (terrain.LINGER_DIR / __import__("getpass").getuser()).touch()

    def cron(self, lines=terrain.CRON_LINES):
        with open(os.path.join(self.state, "crontab"), "w", encoding="utf-8") as f:
            f.write("MAILTO=me\n# >>> brain-in-a-box: the kit\n%s\n# <<< brain-in-a-box\n"
                    % "\n".join(l + " >> out 2>&1" for l in lines))

    def check(self, parcours):
        t = terrain.Etapes()
        terrain.check_linux_scheduler(t, types.SimpleNamespace(home=self.home, parcours=parcours))
        return t

    def fails(self, parcours, words):
        with self.assertRaises(terrain.Echec) as e:
            self.check(parcours)
        self.assertIn(words, str(e.exception))

    def test_the_fresh_install_runs_on_systemd_timers_that_catch_up(self):
        self.timers()
        t = self.check("neuf")
        self.assertEqual((t.details["planificateur"], t.details["linger"]), ("systemd", True))

    def test_a_timer_that_does_not_run_or_differs_fails(self):
        self.timers(active="inactive")
        self.fails("neuf", "gbrain-nightly.timer ne tourne pas (inactive)")
        with open(self.units / "gbrain-lint.timer", "a", encoding="utf-8") as f:
            f.write("# changed\n")
        with open(os.path.join(self.state, "active"), "w") as f:
            f.write("active\n")
        self.fails("neuf", "gbrain-lint.timer absent ou pas la version testée")

    def test_lingering_refused_is_a_failure_of_the_fresh_path_only(self):
        self.timers(linger=False)
        self.fails("neuf", "lingering absent")

    def test_systemd_and_cron_both_would_run_twice(self):
        self.timers()
        self.cron()
        self.fails("neuf", "deux fois")

    def test_the_reinstallation_without_a_terminal_runs_on_cron(self):
        self.cron()
        self.assertEqual(self.check("reinstallation").details["planificateur"], "cron")
        self.fails("neuf", "planificateur cron, attendu systemd")
        self.cron(terrain.CRON_LINES[:2])
        self.fails("reinstallation", "ligne cron absente : $HOME/.claude/hooks/brain/gbrain-lint.sh")

    def test_nothing_scheduled_fails(self):
        self.fails("neuf", "rien ne lance la nuit")


@unittest.skipUnless(os.name == "posix", "a pty: Linux and macOS")
class Terminal(unittest.TestCase):
    """.github/ci/terminal.py, which answers install.sh's questions in the field tests."""

    SCRIPT = ('read -rs -p "  Voyage key: " k; echo; echo "key=[$k]"; '
              'read -r -p "  Install Obsidian? [y/N] " a; echo "obsidian=$a"; [ -t 0 ] && echo tty; exit 5')

    def term(self, *answers):
        argv = [sys.executable, "-I", TERMINAL] + ["--answer=" + a for a in answers] + ["--", "bash", "-c", self.SCRIPT]
        p = subprocess.run(argv, capture_output=True, timeout=60)
        return p.returncode, p.stdout.decode("utf-8", "replace")

    def test_each_question_gets_its_answer_in_a_real_terminal(self):
        rc, out = self.term("Voyage key:=", "Obsidian=y")
        self.assertEqual(rc, 5, out)
        for line in ("key=[]", "obsidian=y", "tty"):
            self.assertIn(line, out.replace("\r", "").splitlines())

    def test_a_question_nobody_expected_stops_the_run(self):
        rc, out = self.term("Voyage key:=")
        self.assertEqual(rc, 3, out)
        self.assertIn("no answer for the question 'Install Obsidian? [y/N]'", out)
        self.assertNotIn("obsidian=", out)

    def test_an_expected_question_never_asked_fails(self):
        p = subprocess.run([sys.executable, "-I", TERMINAL, "--answer=linger=y", "--", "true"], capture_output=True,
                           timeout=60)
        self.assertEqual(p.returncode, 4)
        self.assertIn("never asked about 'linger'", p.stdout.decode())


@unittest.skipIf(sys.platform == "win32", "the weekly lint is a bash job of macOS and Linux")
class UpgradeOnAMonday(unittest.TestCase):
    """montee's coffre-intact: the kit's weekly lint (Monday 08:00, launchd or cron) writes its verdict into
    memory.md on its own. Fired between montee-avant's snapshot and montee, it is not the installer's doing
    (terrain 2026-11-16, macOS montee and Linux reinstallation); every other change still is."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="terrain-lundi-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        h = self.home
        hooks = h / ".claude" / "hooks" / "brain"
        hooks.mkdir(parents=True)
        for script in ("nightly/gbrain-lint.sh", "hooks/_vault_write.py", "hooks/_redact.py"):
            shutil.copy(os.path.join(HERE, "..", script), str(hooks))
        (hooks / "session-logger.py").write_text("# hook\n", encoding="utf-8")
        (h / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
        (h / ".claude" / "CLAUDE.md").write_text("kit\n", encoding="utf-8")
        self.vault = h / "Documents" / "Brain"
        (self.vault / "Profile").mkdir(parents=True)
        shutil.copy(os.path.join(HERE, "..", "..", "vault-skeleton", "Profile", "memory.md"), str(self.vault / "Profile"))
        gbrain = h / ".bun" / "bin" / "gbrain"
        gbrain.parent.mkdir(parents=True)
        gbrain.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        os.chmod(gbrain, 0o755)
        (h / ".gbrain").mkdir()
        self.opts = types.SimpleNamespace(home=h, vm=True, parcours="reinstallation")
        terrain.montee_avant(terrain.Etapes(), self.opts)

    def lint(self, profile="Profile"):
        env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", "")}
        mem = self.vault / profile / "memory.md"
        before = mem.stat().st_ino
        p = subprocess.run(["bash", str(self.home / ".claude" / "hooks" / "brain" / "gbrain-lint.sh")], env=env,
                           capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("<!-- LINT:BEGIN -->", mem.read_text(encoding="utf-8"))
        self.assertNotEqual(mem.stat().st_ino, before, "written over: cut short, the note would lose its end")
        self.assertTrue((self.home / ".brain-in-a-box" / "vault.lock").exists(), "written without the notes' lock")

    def stopped_at(self):
        t = terrain.Etapes()
        try:
            terrain.montee(t, self.opts)
        except terrain.Echec as e:
            return t.nom, str(e), t.details
        return None, "", t.details

    def test_the_lint_writing_memory_md_is_not_a_lost_note(self):
        self.lint()
        step, why, details = self.stopped_at()
        self.assertNotEqual(step, "coffre-intact", why)
        self.assertEqual(details.get("ecrit_par_le_lint"), ["Profile/memory.md"])

    def test_it_writes_in_the_profile_folder_of_an_older_brain_wherever_it_is(self):
        self.vault = self.vault.rename(self.home / "Brain")
        (self.vault / "Profile").rename(self.vault / "Profil")
        self.lint("Profil")
        self.assertIn("doctor", (self.vault / "Profil" / "lint.md").read_text(encoding="utf-8"))
        self.assertFalse((self.vault / "Profile").exists())

    def test_a_line_lost_on_the_same_monday_still_fails(self):
        self.lint()
        mem = self.vault / "Profile" / "memory.md"
        mem.write_text(mem.read_text(encoding="utf-8").replace("## Active decisions\n", ""), encoding="utf-8")
        step, why, _ = self.stopped_at()
        self.assertEqual(step, "coffre-intact")
        self.assertIn("Profile/memory.md", why)

    def test_a_lint_block_with_no_lint_run_still_fails(self):
        self.lint()
        os.remove(str(self.home / ".gbrain" / "lint.log"))
        step, why, _ = self.stopped_at()
        self.assertEqual(step, "coffre-intact")
        self.assertIn("Profile/memory.md", why)


if __name__ == "__main__":
    unittest.main()
