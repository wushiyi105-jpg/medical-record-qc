const $ = (id) => document.getElementById(id);
const api = async (url, options = {}) => {
  const response = await fetch(url, options);
  const text = await response.text();
  let data;
  try { data = JSON.parse(text); } catch { data = { detail: text }; }
  if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
  return data;
};
const post = (url, body) => api(url, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});
const show = (id, message, bad = false) => {
  const el = $(id);
  if (!el) return;
  el.textContent = message;
  el.classList.toggle("bad", bad);
};
const caseJson = () => JSON.parse($("case-json").value);
const loadSample = async () => {
  const sample = await api("/api/sample");
  $("case-json").value = JSON.stringify(sample, null, 2);
  return sample;
};

let bundle = null;

const renderFacts = (draft) => {
  const metrics = draft.hard_facts.metrics;
  const derived = draft.hard_facts.derived;
  const table = $("facts");
  if (table) {
    const body = table.querySelector("tbody");
    body.innerHTML = "";
    Object.keys(metrics).forEach((key) => {
      const item = metrics[key];
      const row = document.createElement("tr");
      row.innerHTML = `<td data-label="指标">${item.label}</td><td data-label="显示">${item.display}</td><td data-label="来源">${item.source_id || ""}</td>`;
      body.appendChild(row);
    });
  }
  if ($("facts-json")) $("facts-json").textContent = JSON.stringify(draft.hard_facts, null, 2);
  if ($("kpi-main")) $("kpi-main").textContent = `${derived.main_code} ${derived.main_text}`;
  if ($("kpi-los")) $("kpi-los").textContent = `${derived.computed_los_days} / ${derived.reported_los_days} 天`;
  if ($("kpi-diff")) $("kpi-diff").textContent = `${draft.candidate_count} / ${draft.critical_diff_ids.length}`;
};

const renderCandidates = (draft) => {
  const table = $("candidates");
  if (!table) return;
  const body = table.querySelector("tbody");
  body.innerHTML = "";
  draft.candidates.forEach((item) => {
    const row = document.createElement("tr");
    row.innerHTML = `<td data-label="差异"><code>${item.diff_id}</code> ${item.title}</td><td data-label="规则事实">${item.metric_display}</td><td data-label="关键">${item.critical ? "是" : ""}</td>`;
    body.appendChild(row);
  });
};

const renderPlan = (data) => {
  const box = $("plan-box");
  if (!box) return;
  const trace = data.plan.trace;
  box.innerHTML = "";
  const head = document.createElement("p");
  head.className = "muted";
  head.textContent = `工具 v${data.plan.summary.tool_version} · ${data.plan.summary.step_count} 步 · 成功调用 ${data.plan.summary.tool_calls} 次`;
  box.appendChild(head);
  trace.forEach((step) => {
    const line = document.createElement("p");
    line.className = "refs";
    line.textContent = `第 ${step.step} 步 ${step.action}${step.tool ? " · " + step.tool : ""} · ${step.ok ? "成功" : "失败"} · ${step.reason || ""}`;
    box.appendChild(line);
  });
  if ($("memo-box")) {
    $("memo-box").innerHTML = `<p><strong>${data.review.stance}</strong></p><p>${data.review.summary}</p>`;
  }
};

const runAgent = async () => {
  const button = $("run-agent");
  button.disabled = true;
  show("status", "规则层重算硬事实，运行时模型开始逐轮查证据…");
  try {
    if (!$("case-json").value.trim()) await loadSample();
    bundle = await post("/api/agent", caseJson());
    if ($("bundle-panel")) $("bundle-panel").hidden = false;
    if ($("bundle-json")) $("bundle-json").textContent = JSON.stringify(bundle, null, 2);
    renderPlan(bundle);
    show("status", `完成：${bundle.plan.summary.step_count} 步、${bundle.plan.summary.tool_calls} 次工具调用，已通过来源、编码与数字门禁。`);
  } catch (error) {
    show("status", `运行失败：${error.message}`, true);
  } finally {
    button.disabled = false;
  }
};

const confirmBundle = async () => {
  if (!bundle) return;
  show("status", "确认中：重算硬事实、模型输出与规划轨迹 SHA…");
  try {
    const record = await post("/api/confirm", bundle);
    $("download-json").href = `/download/${record.review_id}.json`;
    $("download-md").href = `/download/${record.review_id}.md`;
    $("download-json").hidden = false;
    $("download-md").hidden = false;
    show("status", `已保存，正式对象 ${record.review_id}。`);
  } catch (error) {
    show("status", `确认失败：${error.message}`, true);
  }
};

const refreshKpis = async () => {
  if (!$("case-json") || $("case-json").value.trim()) return;
  try {
    const sample = await api("/api/sample");
    $("case-json").value = JSON.stringify(sample, null, 2);
    const draft = await post("/api/intake", sample);
    renderFacts(draft);
    renderCandidates(draft);
    show("status", "已载入样例，可直接运行模型。");
  } catch (error) {
    show("status", `载入样例失败：${error.message}`, true);
  }
};

document.addEventListener("DOMContentLoaded", () => {
  if ($("load-sample")) $("load-sample").addEventListener("click", async () => {
    try {
      const sample = await loadSample();
      const draft = await post("/api/intake", sample);
      renderFacts(draft); renderCandidates(draft);
      show("status", "样例已载入。");
    } catch (error) { show("status", `载入失败：${error.message}`, true); }
  });
  if ($("run-agent")) $("run-agent").addEventListener("click", runAgent);
  if ($("confirm")) $("confirm").addEventListener("click", confirmBundle);
  if ($("case-json")) refreshKpis();
  const model = $("kpi-model");
  if (model) {
    api("/api/model-status").then((data) => {
      model.textContent = data.status === "configured" ? data.model : "未配置";
    }).catch(() => { model.textContent = "未配置"; });
  }
});
