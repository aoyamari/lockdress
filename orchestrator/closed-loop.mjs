// Two model-backed Omega agents. The model can request only its own scoped operation;
// publication, identity checks and the gate decision are never inferred from prose.
import { execFile } from 'node:child_process';
import { appendFileSync, existsSync, mkdirSync, readFileSync } from 'node:fs';
import { basename, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { agent, agentStep, chatCompletionsModel, createOmega, createWorkflowCheckpointer,
  defineWorkflow, FileWorkflowRunStore, jsonObjectSchema, tool } from '@future-agi/omega-core';

const root = resolve(import.meta.dirname, '..');
export function runDirectory(name) {
  if (!/^\d{4}-\d{2}-\d{2}-closed-loop(?:-[a-z0-9]+)?$/.test(name)) throw new Error('Invalid closed-loop name');
  return join(root, 'runs', name);
}

function worker(id, model, instructions, action) {
  return agent({id, name: id, model, instructions, tools: [action], toolConcurrency: 1,
    toolUseBehavior: 'stop_on_first_tool'});
}

export async function runCrew({provider, dir, work, record}) {
  const receipt = join(dir, 'handoff.json');
  let ticket = existsSync(receipt) ? JSON.parse(readFileSync(receipt, 'utf8')) : null;
  let result;
  const publish = tool({name: 'rehearse_publish', description: 'Run Tirion, verify on PostgreSQL, publish only on success.',
    inputSchema: jsonObjectSchema({}, {additionalProperties: false}),
    async execute() {
      ticket ??= await work('publisher');
      if (!ticket.verified || !Number.isSafeInteger(ticket.pr)) throw new Error('Unverified handoff');
      record({agent: 'publisher', tool: 'rehearse_publish', ...ticket});
      return JSON.stringify(ticket);
    }});
  const watch = tool({name: 'watch_gate', description: 'Check the handed-off PR. Repair failed gates via Tirion and repeat PG verification.',
    inputSchema: jsonObjectSchema({pr: {type: 'integer'}}, {required: ['pr'], additionalProperties: false}),
    async execute({pr}) {
      if (!ticket?.verified || !Number.isSafeInteger(pr) || ticket.pr !== pr) throw new Error('Unbound PR');
      result ??= await work('watcher', pr);
      record({agent: 'watcher', tool: 'watch_gate', ...result});
      return JSON.stringify(result);
    }});
  const publisher = worker('publisher', provider.id,
    'Review the requested index migration. Call rehearse_publish once with {} to have Tirion replace the unsafe sample index. The tool verifies safety on disposable clones before publishing.', publish);
  const watcher = worker('watcher', provider.id,
    'Review the handoff. If verified and carrying a commit SHA and replay key, call watch_gate once with its numeric pr. Never invent a PR.', watch);
  const workflow = defineWorkflow({name: 'lockdress-closed-loop', steps: [
    agentStep('publish', publisher), agentStep('gate', watcher, {inputFrom: 'nodes.publish.content'}),
  ]});
  const store = new FileWorkflowRunStore(join(dir, 'omega-store.json'));
  // Keep action names and usage, never provider payloads, reasoning or credentials.
  const tracked = {id: provider.id, supports: provider.supports, async generate(request) {
    const reply = await provider.generate({...request, toolChoice: 'required'});
    record({modelTurn: provider.id, actions: (reply.toolCalls ?? []).map(call => call.name),
      inputTokens: reply.usage?.inputTokens, outputTokens: reply.usage?.outputTokens});
    return reply;
  }};
  const app = createOmega({providers: [tracked]});
  const run = await app.runWorkflow(workflow, 'Rehearse and publish c02_unique_index_sql: CREATE UNIQUE INDEX ux_customers_email ON customers(email).', {
    threadId: basename(dir), checkpointer: createWorkflowCheckpointer({store, durability: 'sync'}),
  });
  record({workflow: run.status, steps: run.steps?.map(s => s.nodeId)});
  if (run.status !== 'succeeded' || result?.state !== 'pass') {
    record({status: 'stopped', reason: 'No confirmed passing PR'});
    throw new Error('No confirmed passing PR');
  }
  record({status: 'succeeded', pr: result.pr});
}

async function main() {
  const dir = runDirectory(process.argv[2]);
  const model = process.env.DEEPSEEK_MODEL || 'deepseek-v4.1-flash-1214';
  const apiKey = process.env.DEEPSEEK_API_KEY;
  delete process.env.DEEPSEEK_API_KEY;
  if (!apiKey) throw new Error('Missing provider configuration');
  mkdirSync(dir, {recursive: true});
  const record = e => appendFileSync(join(dir, 'events.jsonl'), JSON.stringify({at: new Date().toISOString(), ...e}) + '\n');
  const provider = chatCompletionsModel({model, id: model, baseUrl: 'https://api.surplusintelligence.ai/v1', apiKey, retry: false});
  const env = {...process.env};
  process.env.HOME = join(dir, 'omega-home');
  const work = async (role, pr) => {
    record({start: role, model, pr});
    const args = ['-m', 'lockdress_py.closed_loop', basename(dir), role];
    if (pr !== undefined) args.push(String(pr));
    const {stdout} = await promisify(execFile)(join(root, '.venv/bin/python'), args, {cwd: root, env});
    return JSON.parse(stdout);
  };
  await runCrew({provider, dir, work, record});
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(() => { console.error('Closed loop stopped; inspect local ledger and gate results.'); process.exitCode = 1; });
}
