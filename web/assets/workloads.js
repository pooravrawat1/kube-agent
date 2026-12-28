"use strict";

const byId = (id) => document.getElementById(id);
const tree = byId("workload-tree");
const search = byId("workload-search");
const autoRefresh = byId("auto-refresh");
const refreshButton = byId("refresh-workloads");
const picker = byId("container-picker");
const log = byId("container-log");

let jobs = [];
let pods = [];
let selectedKey = null;
let logRequest;
let refreshTimer;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function read(path, signal) {
  const response = await fetch(path, { cache: "no-store", signal });
  const data = await response.json().catch(() => null);
  if (response.ok && data) return data;
  const detail = data?.detail;
  throw new Error(typeof detail === "string" ? detail : detail?.message ?? `HTTP ${response.status}`);
}

function rowKey(kind, item) {
  return `${kind}:${item.uid ?? item.name}`;
}

function selected() {
  return jobs.find((item) => rowKey("Job", item) === selectedKey)
    ?? pods.find((item) => rowKey("Pod", item) === selectedKey);
}

function countReady(pod) {
  return pod.containers.filter((container) => container.ready).length;
}

function completions(job) {
  return job.completions == null ? String(job.succeeded) : `${job.succeeded}/${job.completions}`;
}

function workloadRow(kind, item, description) {
  const key = rowKey(kind, item);
  const row = element("button", undefined, "workload-row");
  row.type = "button";
  row.dataset.resourceKey = key;
  row.setAttribute("aria-pressed", String(selectedKey === key));
  row.setAttribute("aria-controls", "inspector-content");
  row.addEventListener("click", () => {
    selectedKey = key;
    renderTree();
    renderInspector(true);
  });

  const labels = element("span");
  labels.append(element("span", item.name, "workload-name"), element("span", description, "workload-detail"));
  const status = element("span", item.phase ?? item.status, "status");
  status.dataset.status = status.textContent;
  row.append(labels, status);
  return row;
}

function podBranch(children) {
  const branch = element("ul", undefined, "pod-branch");
  for (const pod of children) {
    const item = element("li");
    item.append(workloadRow("Pod", pod, `${countReady(pod)}/${pod.containers.length} ready`));
    branch.append(item);
  }
  return branch;
}

function renderTree() {
  const focus = document.activeElement?.dataset.resourceKey;
  const filter = search.value.trim().toLowerCase();
  const matches = (item) => item.name.toLowerCase().includes(filter);
  const branches = new Map(jobs.map((job) => [job.uid, []]));
  const otherPods = [];
  for (const pod of pods) {
    const branch = pod.owner?.kind === "Job" && branches.get(pod.owner.uid);
    if (branch) branch.push(pod);
    else otherPods.push(pod);
  }

  const rows = document.createDocumentFragment();
  for (const job of jobs) {
    const children = branches.get(job.uid);
    const visiblePods = matches(job) ? children : children.filter(matches);
    if (!matches(job) && !visiblePods.length) continue;
    const item = element("li");
    item.append(workloadRow("Job", job, `${completions(job)} complete`));
    if (visiblePods.length) item.append(podBranch(visiblePods));
    rows.append(item);
  }
  const visibleOtherPods = otherPods.filter(matches);
  if (visibleOtherPods.length) {
    const item = element("li");
    item.append(element("h3", "Pods outside Jobs", "other-pods"), podBranch(visibleOtherPods));
    rows.append(item);
  }
  const empty = byId("workload-empty");
  empty.hidden = rows.hasChildNodes();
  empty.textContent = filter ? "No Jobs or Pods match the filter." : "No Jobs or Pods in this namespace.";
  tree.replaceChildren(rows);
  if (focus) {
    Array.from(tree.querySelectorAll("button"))
      .find((button) => button.dataset.resourceKey === focus)?.focus({ preventScroll: true });
  }
}

function renderFields(list, pairs) {
  list.replaceChildren();
  for (const [label, value] of pairs) {
    if (value == null || value === "") continue;
    const field = element("div");
    field.append(element("dt", label), element("dd", String(value)));
    list.append(field);
  }
}

async function renderContainer(reset) {
  logRequest?.abort();
  const pod = selected();
  const container = pod?.containers?.find((item) => item.name === picker.value);
  renderFields(byId("container-meta"), container ? [
    ["Image", container.image], ["State", container.state], ["Ready", container.ready ? "Yes" : "No"],
    ["Restarts", container.restarts], ["Reason", container.reason], ["Exit code", container.exit_code],
  ] : []);
  if (!container) {
    log.textContent = "No container information yet.";
    return;
  }
  if (reset) log.textContent = "Loading Pod logs…";
  const controller = new AbortController();
  logRequest = controller;
  try {
    const result = await read(`/api/workloads/pods/${encodeURIComponent(pod.name)}/logs?container=${encodeURIComponent(container.name)}`, controller.signal);
    if (!controller.signal.aborted) log.textContent = result.log || "No logs available for this container.";
  } catch (error) {
    if (!controller.signal.aborted) log.textContent = `Couldn’t read logs. ${error.message}`;
  }
}

function renderInspector(reset = false) {
  const item = selected();
  const badge = byId("inspector-state");
  const containerPanel = byId("container-panel");
  byId("inspector-empty").hidden = Boolean(item);
  byId("inspector-content").hidden = !item;
  badge.hidden = !item;
  if (!item) {
    logRequest?.abort();
    return;
  }

  badge.textContent = item.phase ?? item.status;
  badge.dataset.status = badge.textContent;
  byId("resource-name").textContent = item.name;
  const isPod = Boolean(item.containers);
  renderFields(byId("resource-meta"), isPod ? [
    ["Kind", "Pod"], ["Ready", `${countReady(item)}/${item.containers.length}`], ["Node", item.node],
    ["Owner", item.owner && `${item.owner.kind} / ${item.owner.name}`], ["Reason", item.reason],
  ] : [
    ["Kind", "Job"], ["Completions", completions(item)], ["Failed Pods", item.failed], ["Reason", item.reason],
  ]);
  containerPanel.hidden = !isPod;
  if (!isPod) {
    logRequest?.abort();
    return;
  }
  const names = item.containers.map((container) => container.name);
  if (reset || names.join() !== Array.from(picker.options, (option) => option.value).join()) {
    picker.replaceChildren(...names.map((name) => new Option(name, name)));
  }
  picker.disabled = names.length < 2;
  renderContainer(reset);
}

function scheduleRefresh() {
  clearTimeout(refreshTimer);
  if (autoRefresh.checked && !refreshButton.disabled) refreshTimer = setTimeout(refresh, 5000);
}

async function refresh() {
  if (refreshButton.disabled) return;
  clearTimeout(refreshTimer);
  refreshButton.disabled = true;
  const message = byId("workload-error");
  try {
    const data = await read("/api/workloads");
    const previous = selectedKey;
    const newestFirst = (a, b) => String(b.created_at ?? "").localeCompare(String(a.created_at ?? ""));
    jobs = data.jobs.sort(newestFirst);
    pods = data.pods.sort(newestFirst);
    if (!selected()) selectedKey = jobs.length ? rowKey("Job", jobs[0]) : pods.length ? rowKey("Pod", pods[0]) : null;
    byId("namespace-name").textContent = data.namespace;
    byId("workload-counts").textContent = `${jobs.length} Jobs · ${pods.length} Pods`;
    message.hidden = true;
    renderTree();
    renderInspector(previous !== selectedKey);
  } catch (error) {
    message.textContent = `Couldn’t load workloads. ${error.message}`;
    message.hidden = false;
    if (!jobs.length && !pods.length) byId("workload-empty").hidden = true;
  } finally {
    refreshButton.disabled = false;
    scheduleRefresh();
  }
}

search.addEventListener("input", renderTree);
autoRefresh.addEventListener("change", scheduleRefresh);
refreshButton.addEventListener("click", refresh);
picker.addEventListener("change", () => renderContainer(true));
refresh();
