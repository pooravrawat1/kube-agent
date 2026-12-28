"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("task-form");
const prompt = byId("prompt");
const submitButton = byId("submit-task");
const refreshButton = byId("refresh-tasks");
const list = byId("task-list");
const details = byId("task-details");
const output = byId("task-output");
const resultButton = byId("show-result");
const logsButton = byId("show-logs");
const samplePrompt = "Analyze sample.csv and write a report.md with a table of count, sum, mean, minimum, and maximum for each numeric column.";
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

let tasks = [];
let selectedId = null;
let view = "result";
let refreshTimer;
let listRequest = 0;
let detailRequest;
let submissionConflict = false;

const isActive = (task) => task.status === "Pending" || task.status === "Running";

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function notice(id, message) {
  const node = byId(id);
  node.textContent = message;
  node.hidden = !message;
}

async function request(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options });
  const data = await response.json().catch(() => null);
  if (response.ok && data !== null) return data;

  const detail = data?.detail;
  const message = typeof detail === "string" ? detail : detail?.message;
  const taskId = detail?.task_id ? ` (task ${detail.task_id})` : "";
  const error = new Error(message ? `${message}${taskId}` : `API response: HTTP ${response.status}`);
  error.status = response.status;
  throw error;
}

function updateCount() {
  byId("prompt-length").textContent = `${prompt.value.length.toLocaleString()} / 2,000`;
}

function showStatus(node, status) {
  node.textContent = status;
  node.dataset.status = status;
}

function renderList() {
  const focusedId = document.activeElement?.dataset.taskId;
  const rows = document.createDocumentFragment();
  let focusedRow;
  for (const task of tasks) {
    const item = element("li");
    const row = element("button", undefined, "task-row");
    row.type = "button";
    row.dataset.taskId = task.id;
    row.setAttribute("aria-pressed", String(task.id === selectedId));
    row.setAttribute("aria-controls", "task-details");
    row.addEventListener("click", () => selectTask(task.id));
    if (task.id === focusedId) focusedRow = row;

    const status = element("span", undefined, "status");
    showStatus(status, task.status);
    const info = element("span", undefined, "task-info");
    const date = new Date(task.created_at);
    const time = element("time", Number.isNaN(date.getTime()) ? task.id : dateFormat.format(date), "task-date");
    if (!Number.isNaN(date.getTime())) time.dateTime = task.created_at;
    info.append(element("span", task.prompt, "task-prompt"), time);
    row.append(info, status);
    item.append(row);
    rows.append(item);
  }
  list.replaceChildren(rows);
  if (focusedRow) focusedRow.focus({ preventScroll: true });
  const empty = byId("list-empty");
  empty.hidden = tasks.length > 0;
  empty.textContent = "No tasks yet. Submit a prompt to start a Job.";
}

function showOutputMessage(message) {
  output.replaceChildren(element("p", message, "empty"));
}

function showResult(data) {
  const result = data.result;
  output.replaceChildren();
  if (data.report) {
    output.append(element("h3", "report.md"), element("pre", data.report));
  }
  if (result.reply) {
    output.append(element("h3", "Agent reply"), element("p", result.reply, "reply"));
  }
  if (result.error) {
    output.append(element("h3", "Agent error"), element("p", result.error, "notice"));
  }
  if (!output.hasChildNodes()) showOutputMessage("The agent saved a result with no report or reply.");
}

function showLogs(data) {
  if (!data.pods.length) {
    showOutputMessage("No Pod logs are available yet.");
    return;
  }
  const attempts = document.createDocumentFragment();
  for (const pod of data.pods) {
    attempts.append(element("h3", pod.attempt ? `${pod.name} (attempt ${pod.attempt})` : pod.name));
    const info = [pod.phase ?? pod.status, pod.reason, pod.exit_code == null ? "" : `Exit ${pod.exit_code}`];
    attempts.append(element("p", info.filter(Boolean).join(" · "), "pod-info"));
    attempts.append(element("pre", pod.log || "No logs available."));
  }
  output.replaceChildren(attempts);
}

async function showSelection(reset = false) {
  detailRequest?.abort();
  const task = tasks.find((item) => item.id === selectedId);
  details.hidden = !task;
  if (!task) return;

  showStatus(byId("detail-status"), task.status);
  byId("detail-prompt").textContent = task.prompt;
  const worker = task.executor === "workers";
  byId("detail-execution-label").textContent = worker ? "Execution" : "Job";
  byId("detail-job").textContent = worker ? "Worker queue" : task.job_name;
  const podName = task.worker_name ?? task.pod?.name;
  byId("detail-pod").textContent = podName ?? "";
  byId("detail-pod-field").hidden = !podName;
  byId("detail-reason").textContent = task.reason ?? "";
  byId("detail-reason-field").hidden = !task.reason;
  resultButton.setAttribute("aria-pressed", String(view === "result"));
  logsButton.setAttribute("aria-pressed", String(view === "logs"));

  const showingResult = view === "result";
  if (showingResult && isActive(task)) {
    showOutputMessage("The result will appear when the task finishes.");
    return;
  }
  if (reset) showOutputMessage(showingResult ? "Loading result…" : "Loading Pod logs…");
  const controller = new AbortController();
  detailRequest = controller;
  try {
    const data = await request(`/tasks/${encodeURIComponent(task.id)}/${view}`, { signal: controller.signal });
    if (controller.signal.aborted) return;
    if (showingResult) showResult(data);
    else showLogs(data);
  } catch (error) {
    if (!controller.signal.aborted) {
      showOutputMessage(error.status === 409 && showingResult ? "This task has no saved result." : error.message);
    }
  }
}

function selectTask(taskId) {
  selectedId = taskId;
  renderList();
  showSelection(true);
}

async function refreshTasks() {
  const currentRequest = ++listRequest;
  clearTimeout(refreshTimer);
  refreshButton.disabled = true;
  try {
    const updated = await request("/tasks");
    if (currentRequest !== listRequest) return;
    const previous = selectedId;
    const hadActiveTask = tasks.some(isActive);
    tasks = updated;
    if (submissionConflict && hadActiveTask && !tasks.some(isActive)) {
      notice("form-error", "");
      submissionConflict = false;
    }
    if (!tasks.some((task) => task.id === selectedId)) selectedId = tasks[0]?.id ?? null;
    notice("list-error", "");
    renderList();
    await showSelection(previous !== selectedId);
  } catch (error) {
    if (currentRequest !== listRequest) return;
    if (!tasks.length) byId("list-empty").hidden = true;
    notice("list-error", `Couldn’t load tasks. ${error.message}`);
  } finally {
    if (currentRequest === listRequest) {
      refreshButton.disabled = false;
      if (tasks.some(isActive)) refreshTimer = setTimeout(refreshTasks, 2500);
    }
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submitButton.disabled) return;
  submissionConflict = false;
  const value = prompt.value.trim();
  if (!value) {
    notice("form-error", "Enter a prompt before submitting.");
    prompt.focus();
    return;
  }
  notice("form-error", "");
  submitButton.disabled = true;
  submitButton.textContent = "Submitting…";
  try {
    const task = await request("/tasks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt: value }),
    });
    if (prompt.value.trim() === value) prompt.value = "";
    updateCount();
    tasks = [task, ...tasks.filter((item) => item.id !== task.id)];
    view = "result";
    selectTask(task.id);
    refreshTasks();
  } catch (error) {
    submissionConflict = error.status === 409;
    notice("form-error", error.message);
    if (error.status === 409 || error.status === 503) refreshTasks();
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = "Submit task";
  }
});

byId("sample-prompt").addEventListener("click", () => {
  prompt.value = samplePrompt;
  updateCount();
  prompt.focus();
});
prompt.addEventListener("input", updateCount);
refreshButton.addEventListener("click", refreshTasks);
resultButton.addEventListener("click", () => {
  view = "result";
  showSelection(true);
});
logsButton.addEventListener("click", () => {
  view = "logs";
  showSelection(true);
});

refreshTasks();
