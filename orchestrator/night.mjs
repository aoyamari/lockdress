// Overnight run on @future-agi/omega-core 1.5.0: every corpus entry x iteration is one Omega tool step
// (checkpoint "sync" to a FileWorkflowRunStore) that calls `python -m lockdress_py.night entry ...`; the Python
// ledger (JSONL + fsync) makes each step idempotent. kill -9 at any point, rerun with the same --name: finished
// steps come back from the ledger, only the interrupted step is redone. Last step writes the morning report.
//
// node orchestrator/night.mjs --name YYYY-MM-DD[-tag] [--iterations 1] [--scale 1m] [--profiles oltp,longread,idle]
//      [--rewrites tirion] [--crash c01_index_plain] [--slugs c01_index_plain,c03_fk_validate]
import { spawn, spawnSync } from "node:child_process";
import { appendFileSync, mkdirSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  createOmega, createWorkflowCheckpointer, defineWorkflow, FileWorkflowRunStore, jsonObjectSchema, tool, toolStep,
} from "@future-agi/omega-core";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const PY = join(ROOT, ".venv/bin/python");

function parseArgs(argv) {
  const o = { iterations: 1, scale: "1m", profiles: "oltp,longread,idle", rewrites: "tirion", crash: "c01_index_plain", slugs: "" };
  for (let i = 0; i < argv.length; i += 2) {
    const k = argv[i].replace(/^--/, "");
    if (!(k === "name" || k in o)) throw new Error(`unknown option ${argv[i]}`);
    o[k] = argv[i + 1];
  }
  // the run directory is runs/<name>, and <name> starts with the date: runs/2026-12-19/morning-report.md
  if (!o.name || !/^\d{4}-\d{2}-\d{2}[\w.-]*$/.test(o.name)) throw new Error("usage: night.mjs --name YYYY-MM-DD[-tag] [options]");
  o.iterations = Number(o.iterations);
  return o;
}

const opts = parseArgs(process.argv.slice(2));
const out = join(ROOT, "runs", opts.name);
mkdirSync(out, { recursive: true });
const ledger = join(out, "ledger.jsonl");
const env = { ...process.env, LOCKDRESS_PLUG: "1", PYTHONPATH: ROOT };
const events = (rec) => appendFileSync(join(out, "events.jsonl"), JSON.stringify({ ...rec, ts: Date.now(), pid: process.pid }) + "\n");

const sw = spawnSync(PY, ["-m", "lockdress_py.night", "sweep"], { cwd: ROOT, env, encoding: "utf8" });
if (sw.status !== 0) throw new Error(`sweep failed: ${sw.stderr}`);
events({ event: "start", sweep: JSON.parse(sw.stdout), opts });

const nightTool = tool({
  name: "lockdress_night_step",
  description: "Run one idempotent Lockdress overnight step (ledger-guarded).",
  inputSchema: jsonObjectSchema({}, { additionalProperties: true }),
  annotations: { idempotent: true, readOnly: false, destructive: false, risk: "low" },
  async execute(input) {
    const args = ["-m", "lockdress_py.night", ...input.args];
    return await new Promise((ok, fail) => {
      const p = spawn(PY, args, { cwd: ROOT, env, stdio: ["ignore", "pipe", "pipe"] });
      let so = "", se = "";
      p.stdout.on("data", (b) => (so += b));
      p.stderr.on("data", (b) => (se += b));
      p.on("close", (code) => {
        if (code !== 0) return fail(new Error(`${input.args[0]} rc=${code}: ${se.slice(-800)}`));
        const r = JSON.parse(so.trim().split("\n").pop());
        events({ event: "step", key: r.key ?? input.args[0], ran: r.ran });
        ok(r);
      });
    });
  },
});

const slugs = opts.slugs ? opts.slugs.split(",") : readdirSync(join(ROOT, "corpus")).filter((d) => /^c\d\d_/.test(d)).sort();
const common = ["--ledger", ledger, "--out", out, "--scale", opts.scale, "--rewrites", opts.rewrites];
const steps = [];
for (let it = 1; it <= opts.iterations; it++) {
  for (const slug of slugs) {
    steps.push(toolStep(`i${it}__${slug}`, nightTool,
      { arguments: { args: ["entry", ...common, "--slug", slug, "--iter", String(it), "--profiles", opts.profiles] } }));
  }
  if (it === 1 && opts.crash) {
    steps.push(toolStep(`crash__${opts.crash}`, nightTool, { arguments: { args: ["crash", ...common, "--slug", opts.crash] } }));
  }
}
steps.push(toolStep("morning_report", nightTool, { arguments: { args: ["report", "--ledger", ledger, "--out", out] } }));

const workflow = defineWorkflow({ name: `lockdress-night-${opts.name}`, steps });
const app = createOmega({});
const store = new FileWorkflowRunStore(join(out, "omega-store.json"));
const run = await app.runWorkflow(workflow, "night", {
  threadId: `lockdress-night-${opts.name}`,
  checkpointer: createWorkflowCheckpointer({ store, durability: "sync" }),
  maxSupersteps: steps.length + 4,
});
events({ event: "end", status: run.status });
writeFileSync(join(out, "night.json"), JSON.stringify({ status: run.status, steps: steps.length }, null, 2));
if (run.status !== "succeeded") {
  console.error(JSON.stringify(run.output));
  process.exit(1);
}
console.log(`night ${opts.name}: ${run.status} (${steps.length} steps)`);
