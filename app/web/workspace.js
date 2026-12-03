"use strict";

const $ = id => document.getElementById(id);
const titles = {
    chat: "知识库问答", library: "知识库与文档", retrieval: "证据检索",
    tasks: "处理记录", agent: "Agent 工具", evaluation: "自动评测"
};
const taskLabels = {pending: "排队中", processing: "处理中", success: "成功", failed: "失败"};
const methods = [
    ["R1", "固定切分 + FAISS"], ["R2", "结构切分 + FAISS"], ["R3", "固定切分 + BM25"],
    ["R4", "结构切分 + BM25"], ["R5", "结构切分 + RRF混合"], ["R6", "混合 + CrossEncoder"]
];
const state = {
    token: sessionStorage.getItem("rag_token") || "",
    kb: null, libraries: [], conversation: null, view: "chat",
    busy: false, registering: false, evaluation: null, evalBusy: false
};
let evaluationTimer;

function element(tag, value, className) {
    const node = document.createElement(tag);
    if (value != null) node.textContent = value;
    if (className) node.className = className;
    return node;
}

function button(label, callback, style = "secondary") {
    const node = element("button", label, style);
    node.type = "button";
    node.onclick = () => run(callback);
    return node;
}

function empty(target, message) {
    target.replaceChildren(element("p", message, "empty"));
}

function notify(message, error = false) {
    const target = state.token ? $("notice") : $("authStatus");
    target.hidden = !message;
    target.textContent = message;
    target.classList.toggle("error", error);
}

function updateControls() {
    $("kbSelect").disabled = state.busy || !state.libraries.length;
    for (const id of ["authSubmit", "authToggle", "refreshLibrary", "refreshTasks", "refreshHistory", "newChat"]) {
        $(id).disabled = state.busy;
    }
    for (const id of ["chatQuery", "sendChat", "chatMode", "uploadButton", "deleteKb"]) {
        $(id).disabled = state.busy || !state.kb;
    }
    $("startEvaluation").disabled = state.busy || state.evalBusy || state.evaluation?.status === "running";
}

async function run(callback) {
    if (state.busy) return;
    state.busy = true;
    notify("");
    updateControls();
    try {
        await callback();
    } catch (error) {
        notify(error.message, true);
    } finally {
        state.busy = false;
        updateControls();
    }
}

function resetSession() {
    clearTimeout(evaluationTimer);
    sessionStorage.removeItem("rag_token");
    sessionStorage.removeItem("rag_user");
    sessionStorage.removeItem("rag_evaluation_run");
    state.token = "";
    state.kb = null;
    state.libraries = [];
    state.evaluation = null;
    resetChat();
    resetLibraryPanels();
    renderEvaluation();
    setSidebar(false);
    displaySession();
}

function displaySession() {
    const name = sessionStorage.getItem("rag_user") || "用户";
    $("auth").hidden = Boolean(state.token);
    $("app").hidden = !state.token;
    $("account").textContent = name;
    $("avatar").textContent = Array.from(name)[0].toUpperCase();
    updateControls();
}

function requestError(data, fallback) {
    const detail = data?.message || data?.msg || data?.detail;
    if (Array.isArray(detail)) return detail.map(item => item.msg).join("；");
    if (typeof detail === "string") return detail;
    return typeof data === "string" && data ? data : fallback;
}

async function request(path, {method = "GET", body} = {}) {
    const headers = new Headers();
    if (state.token) headers.set("Authorization", "Bearer " + state.token);
    if (body && !(body instanceof FormData)) {
        headers.set("Content-Type", "application/json");
        body = JSON.stringify(body);
    }

    const token = state.token;
    const response = await fetch(path, {method, body, headers, cache: "no-store"});
    if (response.ok) return response;
    const raw = await response.text();
    let data = raw;
    try { data = JSON.parse(raw); } catch {}
    if (response.status === 401 && token && token === state.token) resetSession();
    const error = new Error(requestError(data, "请求失败（HTTP " + response.status + "）"));
    error.status = response.status;
    throw error;
}

async function api(path, options) {
    const response = await request(path, options);
    const data = await response.json();
    if (data && "code" in Object(data) && ![0, 200, "0", "200"].includes(data.code)) {
        throw new Error(requestError(data, "请求未成功"));
    }
    return data?.data ?? data;
}

function requireKb() {
    if (!state.kb) throw new Error("请先创建或选择知识库。");
    return state.kb;
}

function setSidebar(open) {
    $("sidebar").classList.toggle("open", open);
    $("dismissSidebar").hidden = !open;
    $("openSidebar").setAttribute("aria-expanded", String(open));
}

async function switchView(view) {
    state.view = view;
    $("viewTitle").textContent = titles[view];
    for (const name of Object.keys(titles)) $("view-" + name).hidden = name !== view;
    for (const node of $("navigation").querySelectorAll("button")) {
        if (node.dataset.view === view) node.setAttribute("aria-current", "page");
        else node.removeAttribute("aria-current");
    }
    setSidebar(false);
    if (view === "library") await loadLibrary();
    if (view === "tasks") await loadTasks();
}

function resetLibraryPanels() {
    $("kbDetail").textContent = "选择知识库后查看文档。";
    $("docCount").textContent = "";
    empty($("documentList"), "请选择知识库。");
    empty($("taskList"), "请选择知识库。");
    $("retrievalResults").replaceChildren();
    $("agentResult").hidden = true;
    $("agentResult").textContent = "";
    $("uploadStatus").textContent = "";
    $("files").value = "";
    $("chatSource").value = "";
    $("chatFileType").value = "";
}

async function loadLibraries(preferredName) {
    const data = await api("/knowledge_bases/all");
    state.libraries = Array.isArray(data) ? data : data.knowledge_bases || data.kbs || [];
    const selected = state.libraries.find(item => item.name === preferredName)
        || state.libraries.find(item => item.id === state.kb?.id)
        || state.libraries[0];
    $("kbSelect").replaceChildren(new Option("请选择知识库", ""), ...state.libraries.map(
        item => new Option(item.name, String(item.id))
    ));
    await selectKb(selected || null);
}

async function selectKb(kb) {
    const changed = state.kb?.id !== kb?.id;
    state.kb = kb;
    $("kbSelect").value = kb ? String(kb.id) : "";
    $("kbBadge").textContent = kb?.name || "未选知识库";
    if (changed || !kb) {
        resetChat();
        resetLibraryPanels();
    }
    updateWelcome();
    await Promise.all([loadHistory(), refreshActiveLibraryView()]);
}

async function refreshActiveLibraryView() {
    if (state.view === "library") await loadLibrary();
    if (state.view === "tasks") await loadTasks();
}

function updateWelcome() {
    $("chatWelcome").hidden = Boolean($("messageList").children.length);
    $("chatHint").textContent = state.kb
        ? "当前资料范围为「" + state.kb.name + "」。"
        : "先创建一个知识库并上传 PDF，之后就能基于资料提问。";
    $("welcomeLibrary").hidden = Boolean(state.kb);
}

function resetChat() {
    state.conversation = null;
    $("messageList").replaceChildren();
    $("chatQuery").value = "";
    markActiveConversation();
    updateWelcome();
}

function markActiveConversation() {
    for (const row of $("historyList").children) {
        const active = Boolean(state.conversation && row.dataset.conversation === state.conversation);
        row.classList.toggle("active", active);
        const opener = row.querySelector(".history-open");
        if (opener) {
            if (active) opener.setAttribute("aria-current", "true");
            else opener.removeAttribute("aria-current");
        }
    }
}

async function loadHistory() {
    const list = $("historyList");
    if (!state.kb) return empty(list, "请先创建知识库。");
    const items = await api("/chat/conversations?kb_name=" + encodeURIComponent(state.kb.name));
    list.replaceChildren();
    if (!items.length) return empty(list, "还没有历史会话");
    for (const {conversation_id: id, title} of items) {
        const row = element("div", null, "history-row");
        row.dataset.conversation = id;
        const name = title || "未命名会话";
        const opener = button(name, () => openConversation(id), "history-open");
        opener.title = name;
        const remove = button("×", async () => {
            if (!confirm("删除会话「" + name + "」及其消息？")) return;
            await api("/chat/conversation/" + encodeURIComponent(id), {method: "DELETE"});
            if (state.conversation === id) resetChat();
            await loadHistory();
        }, "history-delete");
        remove.setAttribute("aria-label", "删除会话 " + name);
        row.append(opener, remove);
        list.append(row);
    }
    markActiveConversation();
}

async function openConversation(id) {
    const messages = await api("/chat/messages/" + encodeURIComponent(id));
    resetChat();
    state.conversation = id;
    $("chatMode").value = "multi";
    markActiveConversation();
    for (const item of messages) addMessage(item.role, item.content);
    await switchView("chat");
    scrollMessages();
}

function scrollMessages() {
    const scroller = $("chatScroll");
    scroller.scrollTop = scroller.scrollHeight;
}

function sourceCard(item, index) {
    const metadata = item.metadata || {};
    const file = metadata.source || item.source || "未标注来源";
    const score = item.rerank_score ?? item.score;
    const label = String(index + 1) + " · " + file + (Number.isFinite(score) ? " · " + score.toFixed(3) : "");
    const card = element("details", null, "source");
    card.append(element("summary", label), element("div", item.text ?? item.content ?? "", "evidence-text"));
    if (metadata.page != null || item.chunk_id != null) {
        const parts = [metadata.page == null ? "" : "页码 " + metadata.page,
            item.chunk_id == null ? "" : "Chunk " + item.chunk_id].filter(Boolean);
        card.append(element("small", parts.join(" · ")));
    }
    return card;
}

function addMessage(role, content) {
    const user = role === "user";
    const article = element("article", null, user ? "message user" : "message assistant");
    const body = element("div", content, "message-body");
    article.append(element("p", user ? "你" : "助手", "message-label"), body);
    const tools = element("div", null, "message-tools");
    tools.append(button("复制", async () => {
        await navigator.clipboard.writeText(body.textContent);
        notify("已复制。");
    }, "quiet"));
    article.append(tools);
    $("messageList").append(article);
    updateWelcome();
    return {article, body};
}

// The current streaming endpoint emits named events. Detect the next event header
// so blank lines inside an unescaped Qwen text delta survive as well.
async function readChatStream(response, onEvent) {
    if (!response.body) throw new Error("浏览器未收到流式正文。");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    const boundary = /\r?\n\r?\n(?=event:)/;

    function emit(frame) {
        const header = /^event: *([^\r\n]+)\r?\n/.exec(frame);
        if (!header) return;
        const payload = frame.slice(header[0].length)
            .replace(/^data: ?/, "").replace(/\r?\ndata: ?/g, "\n");
        onEvent(header[1].trim(), payload);
    }

    try {
        while (true) {
            const {done, value} = await reader.read();
            buffer += decoder.decode(value, {stream: !done});
            let match;
            while ((match = boundary.exec(buffer))) {
                emit(buffer.slice(0, match.index));
                buffer = buffer.slice(match.index + match[0].length);
            }
            // A complete non-message frame cannot contain literal blank lines.
            if (/^event: *(conversation|source|error)\r?\n/.test(buffer) && /\r?\n\r?\n$/.test(buffer)) {
                emit(buffer.replace(/\r?\n\r?\n$/, ""));
                buffer = "";
            }
            if (done) break;
        }
        if (buffer) emit(buffer.replace(/\r?\n\r?\n$/, ""));
    } finally {
        await reader.cancel().catch(() => {});
        reader.releaseLock();
    }
}

async function sendChat() {
    const kb = requireKb();
    const input = $("chatQuery");
    const query = input.value.trim();
    if (!query) return;
    const multi = $("chatMode").value === "multi";
    const filters = {};
    if ($("chatSource").value.trim()) filters.source = $("chatSource").value.trim();
    const fileType = $("chatFileType").value.trim();
    if (fileType) filters.file_type = "." + fileType.replace(/^\.+/, "");
    if (!multi) $("messageList").replaceChildren();
    addMessage("user", query);
    const {article, body} = addMessage("assistant", "正在生成回答…");
    $("chatQuery").value = "";
    scrollMessages();

    let answer = "";
    try {
        const response = await request("/chat/chat/stream", {
            method: "POST",
            body: {
                query, kb_name: kb.name, conversation_id: multi ? state.conversation : null,
                filters: Object.keys(filters).length ? filters : null
            }
        });
        await readChatStream(response, (type, data) => {
            if (type === "conversation" && multi) {
                state.conversation = JSON.parse(data).conversation_id;
            } else if (type === "message") {
                answer += data;
                body.textContent = answer;
                scrollMessages();
            } else if (type === "source") {
                const sources = JSON.parse(data);
                if (!sources.length) return;
                const details = element("details", null, "message-sources");
                details.append(element("summary", "本次来源（" + sources.length + "）"),
                    ...sources.map(sourceCard));
                article.append(details);
            } else if (type === "error") {
                throw new Error(data);
            }
        });
        if (!answer.trim()) throw new Error("未收到回答正文，请检查后端日志。");
    } catch (error) {
        body.textContent = answer ? answer + "\n\n（连接中断，回答未完成）" : "回答未生成。";
        if (state.token) $("chatQuery").value = query;
        throw error;
    } finally {
        if (state.token) {
            try { await loadHistory(); }
            catch (error) { notify("会话列表刷新失败：" + error.message, true); }
        }
    }
}

async function loadLibrary() {
    if (!state.kb) {
        $("kbDetail").textContent = "创建或选择知识库后添加资料。";
        $("docCount").textContent = "";
        empty($("documentList"), "当前没有选中的知识库。");
        return;
    }
    const name = encodeURIComponent(state.kb.name);
    const [details, documents] = await Promise.all([
        api("/knowledge_bases/" + name),
        api("/files/files_message?kb_name=" + name)
    ]);
    const files = documents.files || [];
    const chunks = files.reduce((sum, file) => sum + (file.chunks?.length || 0), 0);
    $("kbDetail").textContent = details.kb_name + " · ID " + details.kb_id;
    $("docCount").textContent = files.length + " 份文档 · " + chunks + " 个 Chunk";
    const list = $("documentList");
    list.replaceChildren();
    if (!files.length) return empty(list, "当前知识库没有文档。");
    for (const file of files) {
        const card = element("details", null, "panel");
        card.append(element("summary", file.filename + " · " + (file.chunks?.length || 0) + " 个 Chunk"));
        card.addEventListener("toggle", () => {
            if (!card.open || card.children.length > 1) return;
            const inner = element("div", null, "doc-list-inner");
            const actions = element("div", null, "actions");
            actions.append(button("删除文档", async () => {
                if (!confirm("删除「" + file.filename + "」及相关索引？")) return;
                await api("/files/" + file.doc_id + "?kb_name=" + name, {method: "DELETE"});
                await loadLibrary();
            }, "danger"));
            inner.append(actions);
            for (const chunk of file.chunks || []) {
                const entry = element("details", null, "chunk");
                const content = chunk.content || "";
                entry.append(element("summary", "Chunk " + chunk.chunk_index + " · ID " + chunk.id + " · " + Array.from(content).length + " 字符"),
                    element("div", content, "evidence-text"), element("pre", JSON.stringify(chunk.metadata || {}, null, 2)));
                inner.append(entry);
            }
            card.append(inner);
        });
        list.append(card);
    }
}

async function uploadDocuments() {
    const kb = requireKb();
    const files = Array.from($("files").files);
    const outcomes = [];
    for (const [i, file] of files.entries()) {
        $("uploadStatus").textContent = "正在处理 " + (i + 1) + "/" + files.length + " · " + file.name;
        const body = new FormData();
        body.append("file", file);
        body.append("kb_name", kb.name);
        body.append("document_type", $("docType").value);
        try {
            await api("/files/", {method: "POST", body});
            outcomes.push("成功 · " + file.name);
        } catch (error) {
            outcomes.push("失败 · " + file.name + " · " + error.message);
            if (!state.token) break;
        }
    }
    $("files").value = "";
    if (!state.token) return;
    $("uploadStatus").textContent = outcomes.join("\n");
    await loadLibrary();
}

function formatDate(date) {
    if (!date) return "";
    const value = new Date(date);
    return Number.isNaN(value.getTime()) ? date : value.toLocaleString("zh-CN");
}

async function loadTasks() {
    const list = $("taskList");
    if (!state.kb) return empty(list, "请选择知识库。");
    const rows = await api("/tasks/tasks?kb_id=" + encodeURIComponent(state.kb.id));
    list.replaceChildren();
    if (!rows.length) return empty(list, "当前知识库没有处理记录。");
    for (const task of rows) {
        const path = "/tasks/" + encodeURIComponent(task.task_id);
        const card = element("article", null, "panel");
        const heading = element("div", null, "section-head");
        heading.append(element("strong", task.filename, "task-name"),
            element("small", taskLabels[task.status] || task.status));
        const progress = element("div", null, "task-progress");
        const bar = element("progress");
        bar.max = 100;
        bar.value = task.progress || 0;
        bar.setAttribute("aria-label", "处理进度");
        progress.append(bar, element("small", bar.value + "% · " + formatDate(task.created_at)));
        const actions = element("div", null, "actions");
        const detail = element("pre");
        detail.hidden = true;
        actions.append(button("查看详情", async () => {
            const record = await api(path);
            detail.textContent = "记录编号：" + record.task_id + "\n"
                + "状态：" + (taskLabels[record.status] || record.status) + " · " + record.progress + "%\n"
                + (record.error_message || "");
            detail.hidden = false;
        }));
        if (task.status === "failed") actions.append(button("重试", async () => {
            try {
                await api(path + "/retry", {method: "POST"});
                notify("重试处理完成。");
            } finally {
                if (state.token) await loadTasks();
            }
        }));
        if (task.status === "failed" || task.status === "success") actions.append(button("删除记录", async () => {
            if (!confirm("仅删除该处理记录？")) return;
            await api(path, {method: "DELETE"});
            await loadTasks();
        }, "danger"));
        card.append(heading, progress, actions, detail);
        list.append(card);
    }
}

function renderEvaluation() {
    const result = state.evaluation;
    const labels = {running: "运行中", completed: "已完成", failed: "运行失败", unavailable: "运行记录不可用"};
    $("evaluationStatus").textContent = result
        ? (labels[result.status] || result.status) + " · " + result.run_id : "尚未启动";
    $("evaluationOutput").textContent = result?.output_directory || result?.message || "";
    $("evaluationLog").textContent = (result?.log_tail || "").replace(/\u001b\[[0-?]*[ -/]*[@-~]/g, "");
    const rows = $("evaluationRows");
    rows.replaceChildren();
    const percent = value => Number.isFinite(value) ? (value * 100).toFixed(2) + "%" : "—";
    const fixed = (value, digits) => Number.isFinite(value) ? value.toFixed(digits) : "—";
    for (const [method, name] of methods) {
        const row = result?.methods?.find(item => item.method === method) || {};
        const tr = element("tr");
        const label = element("th", method);
        label.scope = "row";
        tr.append(label);
        for (const value of [name, row.evaluated ?? "—", percent(row["Hit@1"]), percent(row["Hit@3"]),
            percent(row["Hit@5"]), fixed(row["MRR@5"], 4), fixed(row.mean_latency_ms, 2)]) {
            tr.append(element("td", String(value)));
        }
        rows.append(tr);
    }
    updateControls();
}

function scheduleEvaluation() {
    clearTimeout(evaluationTimer);
    if (state.evaluation?.status === "running") evaluationTimer = setTimeout(refreshEvaluation, 2500);
}

async function refreshEvaluation() {
    const id = sessionStorage.getItem("rag_evaluation_run");
    if (!id || !state.token || state.evalBusy) return;
    state.evalBusy = true;
    const token = state.token;
    try {
        const result = await api("/course-evaluation/retrieval/" + encodeURIComponent(id));
        if (token === state.token) state.evaluation = result;
    } catch (error) {
        if (token === state.token && error.status === 404) {
            sessionStorage.removeItem("rag_evaluation_run");
            state.evaluation = {status: "unavailable", run_id: id, message: "服务未保留该运行编号，可重新启动评测。"};
        } else if (token === state.token) {
            // Keep the last known state and allow manual refresh after a temporary failure.
            notify("评测结果读取失败：" + error.message, true);
            return;
        }
    } finally {
        state.evalBusy = false;
        renderEvaluation();
    }
    scheduleEvaluation();
}

function form(id, callback) {
    $(id).addEventListener("submit", event => {
        event.preventDefault();
        run(callback);
    });
}

form("authForm", async () => {
    const username = $("username").value.trim();
    if (!username) throw new Error("请输入用户名。");
    const body = {username, password: $("password").value};
    if (state.registering) {
        await api("/auth/register", {method: "POST", body});
        setRegistering(false);
        $("password").value = "";
        notify("注册成功，请登录。");
        return;
    }
    const data = await api("/auth/login", {method: "POST", body});
    state.token = data.access_token;
    sessionStorage.setItem("rag_token", state.token);
    sessionStorage.setItem("rag_user", username);
    $("password").value = "";
    displaySession();
    await switchView("chat");
    await loadLibraries();
});

function setRegistering(enabled) {
    state.registering = enabled;
    $("authTitle").textContent = enabled ? "注册账号" : "登录";
    $("authSubmit").textContent = enabled ? "注册" : "登录";
    $("authToggle").textContent = enabled ? "已有账号？登录" : "没有账号？注册";
    $("password").autocomplete = enabled ? "new-password" : "current-password";
}

$("authToggle").onclick = () => {
    setRegistering(!state.registering);
    notify("");
};
$("logout").onclick = () => {
    if (!state.busy) resetSession();
};
$("openSidebar").onclick = () => setSidebar(true);
$("dismissSidebar").onclick = () => setSidebar(false);
document.addEventListener("keydown", event => {
    if (event.key === "Escape") setSidebar(false);
});
$("navigation").onclick = event => {
    const item = event.target.closest("button[data-view]");
    if (item) run(() => switchView(item.dataset.view));
};
$("kbSelect").onchange = event => run(() => selectKb(
    state.libraries.find(kb => String(kb.id) === event.target.value) || null
));
$("newChat").onclick = () => run(async () => {
    resetChat();
    await switchView("chat");
    if (state.kb) $("chatQuery").focus();
});
$("welcomeLibrary").onclick = () => run(() => switchView("library"));
$("refreshHistory").onclick = () => run(loadHistory);
$("refreshLibrary").onclick = () => run(() => loadLibraries());
$("refreshTasks").onclick = () => run(loadTasks);

form("createKbForm", async () => {
    const name = $("kbName").value.trim();
    if (!name) throw new Error("请输入知识库名称。");
    await api("/knowledge_bases/", {method: "POST", body: {name}});
    $("kbName").value = "";
    await loadLibraries(name);
});

$("deleteKb").onclick = () => run(async () => {
    const kb = requireKb();
    const rows = await api("/tasks/tasks?kb_id=" + encodeURIComponent(kb.id));
    if (rows.some(row => row.status === "pending" || row.status === "processing")) {
        throw new Error("知识库还有待处理或运行中的记录，请先在处理记录中查看。");
    }
    if (!confirm("删除「" + kb.name + "」及其文档和会话？此操作不可撤销。")) return;
    await api("/knowledge_bases/" + encodeURIComponent(kb.name), {method: "DELETE"});
    await loadLibraries();
});

$("chatMode").onchange = resetChat;
$("showFilters").onclick = () => {
    $("chatFilters").hidden = !$("chatFilters").hidden;
    $("showFilters").setAttribute("aria-expanded", String(!$("chatFilters").hidden));
};
$("chatQuery").onkeydown = event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
        event.preventDefault();
        if (!state.busy) $("chatForm").requestSubmit();
    }
};
form("chatForm", sendChat);
form("uploadForm", uploadDocuments);

form("retrievalForm", async () => {
    const kb = requireKb();
    const query = $("retrievalQuery").value.trim();
    if (!query) return;
    const parameters = new URLSearchParams({kb_name: kb.name, query});
    empty($("retrievalResults"), "正在检索…");
    try {
        const rows = await api("/files/search?" + parameters, {method: "POST"});
        const results = Array.isArray(rows) ? rows : [];
        $("retrievalResults").replaceChildren(...results.map(sourceCard));
        if (!results.length) empty($("retrievalResults"), "未找到证据片段。");
        else $("retrievalResults").firstElementChild.open = true;
    } catch (error) {
        empty($("retrievalResults"), "检索未完成。");
        throw error;
    }
});

form("agentForm", async () => {
    const kb = requireKb();
    const query = $("agentQuery").value.trim();
    if (!query) return;
    const target = $("agentResult");
    target.hidden = false;
    target.textContent = "正在查询…";
    try {
        const result = await api("/agent/", {method: "POST", body: {query, kb_name: kb.name}});
        target.textContent = typeof result === "string" ? result : JSON.stringify(result, null, 2);
    } catch (error) {
        target.textContent = "查询未完成。";
        throw error;
    }
});

$("startEvaluation").onclick = () => run(async () => {
    if (state.evalBusy || state.evaluation?.status === "running") return;
    if (!confirm("启动六组纯检索评测？本次使用固定实验索引，不调用 Qwen。")) return;
    state.evaluation = await api("/course-evaluation/retrieval", {method: "POST"});
    sessionStorage.setItem("rag_evaluation_run", state.evaluation.run_id);
    renderEvaluation();
    scheduleEvaluation();
});
$("refreshEvaluation").onclick = refreshEvaluation;

displaySession();
renderEvaluation();
if (state.token) {
    run(loadLibraries);
    refreshEvaluation();
}
