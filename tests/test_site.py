"""Guard the static handbook against source drift, missing sections and private state."""

import json
import os
import statistics
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

from tools import sync_site


class Handbook(TestCase):
    def test_current(self):
        html = sync_site.INDEX.read_text(encoding="utf-8")
        self.assertEqual(html, sync_site.versioned_index(html, sync_site.render()))
        self.assertEqual(
            sync_site.OUTPUT.read_text(encoding="utf-8"),
            sync_site.render(),
            "Сверьте справочник с кодом и выполните python3 -B tools/sync_site.py",
        )

    def test_a_cached_menu_is_refreshed_independently_of_generated_data(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            sync_site, "INDEX", Path(tmp) / "index.html"
        ):
            menu = Path(tmp) / "study.js"
            menu.write_text("old")
            (Path(tmp) / "study.css").write_text("body {}")
            html = (
                '<script src="study.js"></script>\n<script src="skill-data.js"></script>\n'
                '<link href="study.css">\n<a href="#study/parallelism">Open</a>'
            )
            first = sync_site.versioned_index(html, "data")
            self.assertEqual(first.count("?v="), 3)
            self.assertEqual(first, sync_site.versioned_index(first, "data"))
            menu.write_text("new")
            second = sync_site.versioned_index(first, "data")
            self.assertNotEqual(first.splitlines()[0], second.splitlines()[0])
            self.assertEqual(first.splitlines()[1:], second.splitlines()[1:])
            third = sync_site.versioned_index(second, "new data")
            self.assertNotEqual(second.splitlines()[1], third.splitlines()[1])
            self.assertIn('href="#study/parallelism"', third)

    def test_measured_routes_use_the_same_suite(self):
        data = sync_site.data()
        measured = {key: card for key, card in data["cards"].items() if "calibration" in card}
        self.assertTrue(measured)
        for agent in ("kimi", "opencode2"):
            key = agent + "/" + data["routes"][agent]["configured"]
            self.assertIn(key, measured)
            self.assertEqual(measured[key]["context_tokens"], 1048576)
        for key, card in measured.items():
            suite = card["calibration"]
            self.assertEqual(
                suite["suite"],
                sync_site.orchestrator.digest(sync_site.orchestrator.calibration.suite()),
            )
            self.assertTrue(card["context_note"])
            for row in suite["results"]:
                self.assertEqual(row["total"], len(row["runs_s"]) * suite["cases"])
                self.assertEqual(row["median_s"], round(statistics.median(row["runs_s"]), 3))
                self.assertLessEqual(row["correct"], row["total"])
                if key.startswith("kimi/"):
                    self.assertEqual(row["proof"], "verified")
        self.assertNotIn("expected", json.dumps(measured))

    def test_private_settings_are_ignored(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"ADAPTIVE_HOME": folder}):
            path = Path(folder) / "preferences.json"
            path.write_text('{"max_parallel":99,"max_local":55,"telemetry_file":"PRIVATE"}')
            cards = Path(folder) / "cards.json"
            cards.write_text('{"kimi":{"watch":"PRIVATE"}}')
            text = sync_site.render()
            self.assertNotIn("PRIVATE", text)
            self.assertNotIn('"max_parallel"', text)
            self.assertNotIn('"max_local": 55', text)
            self.assertEqual({path, cards}, set(Path(folder).iterdir()))

    def test_detection_includes_instructions_and_scripts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(sync_site, "SKILL", root):
                before = sync_site.revision()
                for file in ("SKILL.md", "config.json", "implementation.py", "openai.yaml"):
                    (root / file).write_text("change")
                    after = sync_site.revision()
                    self.assertNotEqual(before, after)
                    before = after
                (root / "cache.pyc").touch()
                self.assertEqual(before, sync_site.revision())

    @skipUnless(shutil.which("node"), "Node is required to check the JavaScript handbook index")
    def test_handbook_coverage(self):
        script = r"""
const assert = require('node:assert/strict');
const fs = require("node:fs");
const vm = require("node:vm");
const files = [...fs.readFileSync("index.html", "utf8").matchAll(/<script defer src="([^"]+)"/g)]
  .map(m=>m[1].split("?")[0]);
assert.equal(files.at(-1), "app.js");
for (const file of files) new vm.Script(fs.readFileSync(file, "utf8"), {filename:file});
const context = vm.createContext({});
for(const file of files.slice(0,-1)) vm.runInContext(fs.readFileSync(file,"utf8"),context,{filename:file});
const {skill, manual, strategies, nodes, resourceSections, principles, agentNames, billing,
  diagram, studySections, studyAgents, orcaViews, orcaTopics, teamPlans, teamModes, teamPriorities, pages} =
  vm.runInContext("({skill, manual, strategies, nodes, resourceSections, principles, agentNames, billing, "+
      "diagram, studySections, studyAgents, orcaViews, orcaTopics, teamPlans, teamModes, teamPriorities, pages})", context);
assert.deepEqual(Object.keys(skill.commands).sort(), Object.keys(manual).sort());
assert.equal(resourceSections.measures[2].length, skill.advice.families.length+1);
for(const key of skill.advice.families) assert.ok(resourceSections.measures[2].some(([name]) => name.endsWith(" · "+key)));
assert.ok(resourceSections.worktrees && manual.recommend && manual.cleanup);
assert.deepEqual([...skill.strategies], Object.values(strategies).map(row => row[0]));
for(const [id, route] of Object.entries(skill.routes)){
  assert.ok(agentNames[id] && billing[route.billing], id);
}
for(const key of Object.keys(skill.cards)) assert.ok(skill.routes[key.split("/")[0]],key);
for(const compact of [true,false]){
  const svg = diagram("core",compact);
  for(const key of Object.keys(nodes)) assert.ok(svg.includes('data-node="'+key+'"'),key);
  assert.ok(!svg.includes("undefined"));
}
for(const agent of Object.keys(studyAgents)){
  assert.equal(Object.entries(skill.cards).filter(([name,c])=>name.startsWith(agent+"/") && c.field).length,1);
}
const sections={overview:nodes, orca:orcaTopics, team:teamPlans, strategies, study:studySections, models:skill.routes, resources:resourceSections, commands:manual};
assert.deepEqual(Object.keys(teamPlans),Object.keys(skill.team.plans));
assert.deepEqual(Object.keys(teamModes),[...skill.team.modes]);
assert.deepEqual(Object.keys(teamPriorities),[...skill.team.priorities]);
for(const key of skill.team.coupling) assert.ok(JSON.stringify(resourceSections.choice).includes(key));
for(const [, , , key] of Object.values(teamModes)) assert.ok(manual[key]);
assert.deepEqual(Object.keys(pages).sort(),Object.keys(sections).sort());
for (const view of ["current","child","ask"]) assert.equal(orcaTopics[view].view,view);
for (const topic of Object.values(orcaTopics)) assert.ok(orcaViews[topic.view] && topic.text && topic.note);
const links=[...Object.values(nodes),...Object.values(orcaTopics),...Object.values(teamPlans),...Object.values(teamPriorities)].map(n=>n.link[1]).concat(principles.map(row=>row[4]));
for(const url of links){
  const [page, key]=url.split("/");
  assert.ok(sections[page] && (!key || sections[page][key]), url);
}
"""
        subprocess.run(["node", "-e", script], cwd=sync_site.OUTPUT.parent, check=True)
