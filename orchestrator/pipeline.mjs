// Durable per-trial pipeline on @future-agi/omega-core 1.5.0.
// Each step is an Omega tool step that calls `python -m lockdress_py.trial step ...`; Omega checkpoints after every
// step to a FileWorkflowRunStore (durability "sync"), and the Python ledger (JSONL + fsync) makes each step
// idempotent per (migration, scale, profile, step). Re-running with the same --name resumes the same thread.
//
// node orchestrator/pipeline.mjs --name NAME [--scale 100k] [--profile oltp] corpus/c01_index_plain corpus/c03_fk_validate
import { spawn, spawnSync } from "node:child_process";
import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  createOmega, createWorkflowCheckpointer, defineWorkflow, FileWorkflowRunStore, jsonObjectSchema, tool, toolStep,
} from "@future-agi/omega-core";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const PY = join(ROOT, ".venv/bin/python");
const STEPS = ["lint", "load", "correct", "report"];

function parseArgs(argv) {
  const o = { scale: "100k", profile: "oltp", migrations: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--name") o.name = argv[++i];
    else if (a === "--scale") o.scale = argv[++i];
    else if (a === "--profile") o.profile = argv[++i];
    else o.migrations.push(resolve(a));
  }
  if (!o.name || o.migrations.length === 0) throw new Error("usage: pipeline.mjs --name NAME [--scale] [--profile] <corpus dirs...>");
  return o;
}

const opts = parseArgs(process.argv.slice(2));
const out = join(ROOT, "runs/plug", opts.name);
mkdirSync(out, { recursive: true });
const ledger = join(out, "ledger.jsonl");
const env = { ...process.env, LOCKDRESS_PLUG: "1", PYTHONPATH: ROOT };
const events = (rec) => appendFileSync(join(out, "events.jsonl"), JSON.stringify({ ...rec, ts: Date.now(), pid: process.pid }) + "\n");

// Orphan sweep at every start: clones left by a killed run are dropped before anything else.
const sw = spawnSync(PY, ["-m", "lockdress_py.trial", "sweep"], { cwd: ROOT, env, encoding: "utf8" });
if (sw.status !== 0) throw new Error(`sweep failed: ${sw.stderr}`);
events({ event: "start", sweep: JSON.parse(sw.stdout) });

const stepTool = tool({
  name: "lockdress_step",
  description: "Run one idempotent Lockdress pipeline step (ledger-guarded).",
  inputSchema: jsonObjectSchema({}, { additionalProperties: true }),
  annotations: { idempotent: true, readOnly: false, destructive: false, risk: "low" },
  async execute(input) {
    const args = ["-m", "lockdress_py.trial", "step", "--ledger", ledger, "--out", out, "--migration", input.migration,
      "--scale", input.scale, "--profile", input.profile, "--step", input.step];
    return await new Promise((ok, fail) => {
      const p = spawn(PY, args, { cwd: ROOT, env, stdio: ["ignore", "pipe", "pipe"] });
      let so = "", se = "";
      p.stdout.on("data", (b) => (so += b));
      p.stderr.on("data", (b) => (se += b));
      p.on("close", (code) => {
        if (code !== 0) return fail(new Error(`step ${input.step} rc=${code}: ${se.slice(-800)}`));
        const r = JSON.parse(so.trim().split("\n").pop());
        events({ event: "step", key: r.key, ran: r.ran });
        ok(r);
      });
    });
  },
});

const steps = [];
for (const m of opts.migrations) {
  const slug = m.split("/").pop();
  for (const step of STEPS) {
    steps.push(toolStep(`${slug}__${step}`, stepTool, { arguments: { migration: m, scale: opts.scale, profile: opts.profile, step } }));
  }
}
const workflow = defineWorkflow({ name: `lockdress-${opts.name}`, steps });
const app = createOmega({});
const store = new FileWorkflowRunStore(join(out, "omega-store.json"));
const run = await app.runWorkflow(workflow, "rehearse", {
  threadId: `lockdress-${opts.name}`,
  checkpointer: createWorkflowCheckpointer({ store, durability: "sync" }),
  maxSupersteps: steps.length + 4,
});
events({ event: "end", status: run.status });
writeFileSync(join(out, "pipeline.json"), JSON.stringify({ status: run.status, steps: run.steps?.length }, null, 2));
if (run.status !== "succeeded") {
  console.error(JSON.stringify(run.output));
  process.exit(1);
}
console.log(`pipeline ${opts.name}: ${run.status}`);
