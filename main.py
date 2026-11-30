from app.api.course_evaluation import course_evaluation_router
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from app.api.tasks import tasks_router
from app.api.auth import user_router
from app.api.knowledge_base import kb_router
from app.api.chat import chat_router
from app.api.upload import upload_router as upload_router
from app.exceptions.handlers import register_exception_handlers
from app.api.agent import agent_router

app = FastAPI(title="AI知识库助手")

# CORS配置
app.add_middleware(
    CORSMiddleware,

    # 允许访问后端的前端地址
    allow_origins=[
        "http://localhost:5173",
    ],

    # 允许前端携带 Cookie、Token、身份凭证 发起请求
    allow_credentials=True,
    allow_methods=[
        "*"
    ],
    allow_headers=[
        "*"
    ],
)

register_exception_handlers(app)
app.include_router(user_router)
app.include_router(upload_router)
app.include_router(chat_router)
app.include_router(kb_router)
app.include_router(course_evaluation_router)
app.include_router(tasks_router)
app.include_router(agent_router)



# 内置前端，复用现有API接口。
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    return r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>RAG知识库助手</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f4f7fb;color:#23324a;font:15px system-ui,"Microsoft YaHei",sans-serif}
header{background:#173b59;color:white;padding:20px 4%;display:flex;justify-content:space-between;align-items:center}
h1{font-size:23px;margin:0}
header small{color:#bbd7e7}
main{max-width:1320px;margin:24px auto;padding:0 20px}
.card{background:white;border:1px solid #dce5ee;border-radius:12px;padding:22px;margin-bottom:18px}
input,select,textarea,button{font:inherit;border-radius:6px;border:1px solid #ccd9e3;padding:9px}
button{cursor:pointer;background:#146e85;color:white;border:0}
button.secondary{background:#e9eff5;color:#24445b}
button.danger{background:#b14343}
button:disabled{opacity:.5;cursor:wait}
input,select,textarea{max-width:100%}
textarea{width:100%;min-height:85px}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.grid{display:grid;grid-template-columns:260px 1fr;gap:20px}
nav{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:18px}
nav button{background:#e8eff6;color:#345}
nav button.active{background:#146e85;color:white}
h2{font-size:18px;margin:0 0 16px}
pre,.text{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.7}
pre{max-height:420px;overflow:auto;background:#f6f8fa;padding:14px}
details{border-top:1px solid #e3eaf1;padding:12px 0}
summary{cursor:pointer}
#notice{position:sticky;top:0;padding:12px;background:#e5f3f4;margin-bottom:14px;white-space:pre-wrap}
#notice.error{background:#ffe9e6;color:#9a3025}
.hidden{display:none!important}
.bubble{padding:14px;background:#f1f5f9;border-radius:8px;margin:10px 0;white-space:pre-wrap;overflow-wrap:anywhere}
.bubble.user{background:#e7f3f2}
.muted{color:#718498;font-size:13px}
#kbList button{display:block;width:100%;text-align:left;margin:6px 0}
@media(max-width:760px){
    .grid{grid-template-columns:1fr}
    header{gap:12px;flex-wrap:wrap}
}
</style>
</head>
<body>
<header>
    <div>
        <h1>RAG 知识库助手</h1>
        <small>文档管理 · 混合检索 · 单轮知识库问答</small>
    </div>
    <div class="row">
        <span id="account"></span>
        <button class="secondary" id="logout">退出登录</button>
        <a href="/docs" style="color:white" target="_blank">API文档</a>
    </div>
</header>

<main>
    <div id="notice" role="status">请登录后选择知识库。</div>

    <section id="login" class="card">
        <h2>登录 / 注册</h2>
        <form id="loginForm" class="row">
            <input id="username" placeholder="用户名" required autocomplete="username">
            <input id="password" type="password" placeholder="密码"
                   required autocomplete="current-password">
            <button>登录</button>
            <button type="button" id="register" class="secondary">注册账号</button>
        </form>
    </section>

    <div id="workspace" class="grid hidden">
        <aside>
            <div class="card">
                <h2>我的知识库</h2>
                <div class="row">
                    <input id="kbName" placeholder="新知识库名称" style="width:100%">
                    <button id="createKB">创建</button>
                    <button id="refreshKB" class="secondary">刷新</button>
                </div>
                <div id="kbList"></div>
            </div>
        </aside>

        <section>
            <div class="card">
                <div class="row" style="justify-content:space-between">
                    <h2 id="selected">请选择知识库</h2>
                    <button class="danger" id="deleteKB">删除当前知识库</button>
                </div>

                <nav id="tabs">
                    <button data-tab="documents" class="active">文档与Chunk</button>
                    <button data-tab="retrieval">知识库检索</button>
                    <button data-tab="chat">单轮知识库问答</button>
                <button data-tab="evaluation">自动评测</button>
</nav>

                
<div id="evaluation" class="panel hidden">
    <h2>六组纯检索自动评测</h2>
    <p class="muted">使用固定实验索引 v2_textfix，以及当前80题中的48条常规题。
    20条边界、12条对抗题不计入Hit/MRR。不调用Qwen。
    本页评测不使用左侧当前选中的在线知识库，也不重建索引。</p>
    <div class="row">
        <button id="startEvaluation" type="button">启动六组评测</button>
        <button id="refreshEvaluation" type="button" class="secondary">刷新结果</button>
    </div>
    <p id="evaluationStatus">尚未启动评测。</p>
    <div style="overflow-x:auto">
        <table id="evaluationTable" style="width:100%;border-collapse:collapse" border="1" cellpadding="8">
            <thead><tr><th>组别</th><th>方案</th><th>题数</th><th>Hit@1</th><th>Hit@3</th><th>Hit@5</th><th>MRR@5</th><th>平均耗时(ms)</th></tr></thead>
            <tbody id="evaluationRows"></tbody>
        </table>
    </div>
    <p id="evaluationOutput" class="muted"></p>
    <details><summary>运行日志</summary><pre id="evaluationLog"></pre></details>
</div>
<div id="documents" class="panel">
                    <h2>上传PDF</h2>
                    <form id="uploadForm">
                        <div class="row">
                            <input id="files" type="file" accept=".pdf" multiple required>
                            <select id="docType">
                                <option value="operation">操作说明</option>
                                <option value="programming">编程</option>
                                <option value="parameter">参数</option>
                                <option value="diagnosis">诊断</option>
                                <option value="equipment">设备</option>
                                <option value="commissioning">调试</option>
                                <option value="function">功能</option>
                                <option value="safety">安全</option>
                                <option value="installation">安装</option>
                            </select>
                            <button>上传并处理</button>
                            <button type="button" class="secondary" id="refreshDocs">
                                刷新文档
                            </button>
                        </div>
                        <p class="muted">
                            逐份执行解析、切分、向量化与入库；处理完成前请勿重复提交。
                        </p>
                    </form>
                    <div id="docList"></div>
                </div>

                <div id="retrieval" class="panel hidden">
                    <h2>检索证据（不生成答案）</h2>
                    <form id="searchForm">
                        <textarea id="searchQuery" required
                                  placeholder="输入技术问题、G代码或配置参数"></textarea>
                        <button>开始检索</button>
                    </form>
                    <div id="searchResults"></div>
                </div>

                <div id="chat" class="panel hidden">
                    <h2>单轮知识库问答</h2>
                    <p class="muted">
                        每次提问独立处理，不继承上一轮对话。
                        问答调用已配置的Qwen API；检索页面不调用生成模型。
                    </p>
                    <div id="messages"></div>
                    <form id="chatForm">
                        <textarea id="chatQuery" required
                                  placeholder="基于当前知识库提问，请提供完整的问题条件"></textarea>
                        <button>发送</button>
                    </form>
                    <details>
                        <summary>本次回答来源</summary>
                        <pre id="sources"></pre>
                    </details>
                </div>
            </div>
        </section>
    </div>
</main>

<script>
const $ = id => document.getElementById(id);

let token = sessionStorage.getItem('rag_token') || '';
let kb = null;
let documents = [];
let busy = false;

function notice(message, error = false) {
    $('notice').textContent = message;
    $('notice').classList.toggle('error', error);
}

function showError(error) {
    notice(error.message || String(error), true);
}

async function request(url, options = {}) {
    const headers = new Headers(options.headers || {});

    if (token) {
        headers.set('Authorization', 'Bearer ' + token);
    }

    if (options.body && !(options.body instanceof FormData)) {
        headers.set('Content-Type', 'application/json');
    }

    const response = await fetch(url, {...options, headers});

    if (!response.ok) {
        let detail = await response.text();

        try {
            detail = JSON.parse(detail);
        } catch {}

        if (response.status === 401) {
            token = '';
            sessionStorage.removeItem('rag_token');
            view();
        }

        throw Error(
            typeof detail === 'string' ? detail : JSON.stringify(detail)
        );
    }

    return response;
}

async function api(url, options = {}) {
    const data = await (await request(url, options)).json();

    if (data.code !== undefined && ![0, 200, '200'].includes(data.code)) {
        throw Error(data.msg || JSON.stringify(data));
    }

    return data.data ?? data;
}

function needKB() {
    if (!kb) throw Error('请先选择知识库');
    return encodeURIComponent(kb.name);
}

function view() {
    $('login').classList.toggle('hidden', !!token);
    $('workspace').classList.toggle('hidden', !token);
    $('logout').classList.toggle('hidden', !token);
    $('account').textContent = token
        ? (sessionStorage.getItem('rag_user') || '已登录')
        : '';
}

function button(label, fn, style = 'secondary') {
    const element = document.createElement('button');
    element.textContent = label;
    element.className = style;
    element.onclick = () => Promise.resolve().then(fn).catch(showError);
    return element;
}

function text(tag, value, cls = '') {
    const element = document.createElement(tag);
    element.textContent = typeof value === 'string'
        ? value
        : JSON.stringify(value, null, 2);
    element.className = cls;
    return element;
}

async function refreshKB() {
    const data = await api('/knowledge_bases/all');
    const list = Array.isArray(data)
        ? data
        : (data.knowledge_bases || data.kbs || []);

    $('kbList').replaceChildren();

    for (const item of list) {
        $('kbList').append(button(item.name, () => selectKB(item)));
    }

    if (kb && !list.some(item => item.id === kb.id)) {
        kb = null;
        $('selected').textContent = '请选择知识库';
    }

    return list;
}

async function selectKB(item) {
    if (busy) throw Error('请等待当前操作完成');

    kb = item;
    $('selected').textContent = item.name + ' · ID ' + item.id;
    $('messages').replaceChildren();
    $('sources').textContent = '';
    $('searchResults').replaceChildren();

    await loadDocs();
    notice('已选择知识库：' + item.name);
}

async function loadDocs() {
    const data = await api('/files/files_message?kb_name=' + needKB());
    documents = data.files || [];

    const chunkCount = documents.reduce(
        (count, document) => count + (document.chunks || []).length,
        0
    );

    $('docList').replaceChildren(
        text('p', `${documents.length}份文档 · ${chunkCount}个Chunk`)
    );

    for (const documentItem of documents) {
        const box = document.createElement('details');

        box.append(
            text(
                'summary',
                `${documentItem.filename} · ${(documentItem.chunks || []).length}个Chunk`
            )
        );

        box.append(button('删除文档', async () => {
            if (confirm('删除该文档及其索引？')) {
                await api(
                    '/files/' + documentItem.doc_id + '?kb_name=' + needKB(),
                    {method: 'DELETE'}
                );
                await loadDocs();
            }
        }, 'danger'));

        for (const chunk of documentItem.chunks || []) {
            const item = document.createElement('details');

            item.append(
                text(
                    'summary',
                    `Chunk ${chunk.chunk_index} · ID ${chunk.id} · ${(chunk.content || '').length}字符`
                ),
                text('pre', chunk.content || ''),
                text('pre', chunk.metadata || {})
            );

            box.append(item);
        }

        $('docList').append(box);
    }
}

function bubble(role, content) {
    const element = text(
        'div',
        (role === 'user' ? '你：' : '助手：') + content,
        'bubble ' + role
    );
    $('messages').append(element);
    return element;
}

function submit(form, fn) {
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (busy) return;

        busy = true;

        const buttons = [...document.querySelectorAll('button')];
        buttons.forEach(button => button.disabled = true);

        try {
            await fn();
        } catch (error) {
            showError(error);
        } finally {
            busy = false;
            buttons.forEach(button => button.disabled = false);
        }
    });
}

submit($('loginForm'), async () => {
    const data = await api('/auth/login', {
        method: 'POST',
        body: JSON.stringify({
            username: $('username').value,
            password: $('password').value
        })
    });

    token = data.access_token;
    sessionStorage.setItem('rag_token', token);
    sessionStorage.setItem('rag_user', $('username').value);

    $('password').value = '';
    view();
    await refreshKB();
    notice('登录成功，请选择知识库');
});

$('register').onclick = async () => {
    try {
        await api('/auth/register', {
            method: 'POST',
            body: JSON.stringify({
                username: $('username').value,
                password: $('password').value
            })
        });
        notice('注册成功，请登录');
    } catch (error) {
        showError(error);
    }
};

$('logout').onclick = () => {
    token = '';
    kb = null;
    sessionStorage.removeItem('rag_token');
    sessionStorage.removeItem('rag_user');
    location.reload();
};

$('createKB').onclick = async () => {
    try {
        if (!$('kbName').value.trim()) {
            throw Error('请输入知识库名称');
        }

        await api('/knowledge_bases/', {
            method: 'POST',
            body: JSON.stringify({name: $('kbName').value.trim()})
        });

        $('kbName').value = '';
        await refreshKB();
    } catch (error) {
        showError(error);
    }
};

$('refreshKB').onclick = () => refreshKB().catch(showError);

$('deleteKB').onclick = async () => {
    try {
        const name = needKB();

        if (confirm('删除整个知识库及所有文档？此操作不可撤销。')) {
            await api('/knowledge_bases/' + name, {method: 'DELETE'});

            kb = null;
            $('docList').replaceChildren();
            $('messages').replaceChildren();
            $('sources').textContent = '';
            $('searchResults').replaceChildren();

            await refreshKB();
            $('selected').textContent = '请选择知识库';
        }
    } catch (error) {
        showError(error);
    }
};

$('tabs').onclick = event => {
    const tab = event.target.dataset.tab;
    if (!tab) return;

    for (const panel of document.querySelectorAll('.panel')) {
        panel.classList.toggle('hidden', panel.id !== tab);
    }

    for (const button of $('tabs').children) {
        button.classList.toggle('active', button === event.target);
    }
};

submit($('uploadForm'), async () => {
    const name = decodeURIComponent(needKB());
    const files = [...$('files').files];

    for (let i = 0; i < files.length; i++) {
        notice(`正在处理 ${i + 1}/${files.length}：${files[i].name}，请勿重复上传`);

        const body = new FormData();
        body.append('file', files[i]);
        body.append('kb_name', name);
        body.append('document_type', $('docType').value);

        await api('/files/', {method: 'POST', body});
    }

    $('files').value = '';
    await loadDocs();
    notice('上传处理完成，请展开文档核对Chunk');
});

$('refreshDocs').onclick = () => loadDocs().catch(showError);

submit($('searchForm'), async () => {
    const name = needKB();
    notice('正在检索');

    const data = await api(
        '/files/search?kb_name=' + name +
        '&query=' + encodeURIComponent($('searchQuery').value),
        {method: 'POST'}
    );

    $('searchResults').replaceChildren();

    for (const documentItem of Array.isArray(data) ? data : [data]) {
        const box = document.createElement('details');
        box.open = true;

        box.append(
            text(
                'summary',
                String(
                    documentItem.metadata?.source ||
                    documentItem.source ||
                    '检索结果'
                ) + ' · ' + (documentItem.score ?? '')
            ),
            text('pre', documentItem.content || documentItem.text || documentItem),
            text('pre', documentItem.metadata || {})
        );

        $('searchResults').append(box);
    }

    notice('检索完成，未调用Qwen生成答案');
});

submit($('chatForm'), async () => {
    const name = decodeURIComponent(needKB());
    const query = $('chatQuery').value;

    $('messages').replaceChildren();
    $('sources').textContent = '';

    bubble('user', query);
    const output = bubble('assistant', '');
    notice('正在生成回答');

    let answer = '';

    const response = await request('/chat/chat/stream', {
        method: 'POST',
        body: JSON.stringify({
            query,
            kb_name: name,
            conversation_id: null
        })
    });

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    function handleEvent(block) {
        const lines = block.split('\n');
        const type = lines.find(line => line.startsWith('event:'))
            ?.slice(6).trim();

        const data = lines
            .filter(line => line.startsWith('data:'))
            .map(line => line.slice(5).replace(/^ /, ''))
            .join('\n');

        if (type === 'message') {
            answer += data;
            output.textContent = '助手：' + answer;
        } else if (type === 'source') {
            $('sources').textContent = JSON.stringify(
                JSON.parse(data), null, 2
            );
        } else if (type === 'error') {
            throw Error(data);
        }
    }

    while (true) {
        const {value, done} = await reader.read();

        buffer += decoder.decode(
            value || new Uint8Array(),
            {stream: !done}
        );

        // 兼容SSE的CRLF和LF换行。
        let separator;

        while ((separator = /\r?\n\r?\n/.exec(buffer)) !== null) {
            const block = buffer.slice(0, separator.index);
            buffer = buffer.slice(separator.index + separator[0].length);
            handleEvent(block.replace(/\r\n/g, '\n'));
        }

        if (done) break;
    }

    if (buffer.trim()) {
        handleEvent(buffer.replace(/\r\n/g, '\n'));
    }

    if (!answer) {
        throw Error('未收到回答正文，请检查后端日志');
    }

    $('chatQuery').value = '';
    notice('回答完成，请结合来源核对技术内容');
});

view();

if (token) {
    refreshKB().catch(showError);
}

let evaluationRunId = sessionStorage.getItem('rag_evaluation_run') || '';
let evaluationTimer = null;
let evaluationLoading = false;
let evaluationRunning = false;

function renderEvaluation(result) {
    evaluationRunning = result.status === 'running';
    $('startEvaluation').disabled = evaluationRunning;
    const labels = {running: '运行中', completed: '已完成', failed: '失败'};
    $('evaluationStatus').textContent = (labels[result.status] || result.status)
        + ' · 编号：' + result.run_id;
    $('evaluationOutput').textContent = '结果目录：' + result.output_directory;
    $('evaluationLog').textContent = result.log_tail || '等待日志输出……';
    $('evaluationRows').replaceChildren();
    for (const row of result.methods || []) {
        const tr = document.createElement('tr');
        const percent = value => value == null ? '—' : (value * 100).toFixed(2) + '%';
        const values = [row.method, row.name, row.evaluated,
            percent(row['Hit@1']), percent(row['Hit@3']), percent(row['Hit@5']),
            row['MRR@5'] == null ? '—' : row['MRR@5'].toFixed(4),
            row.mean_latency_ms == null ? '—' : row.mean_latency_ms.toFixed(2)];
        for (const value of values) tr.append(text('td', String(value)));
        $('evaluationRows').append(tr);
    }
}

async function refreshEvaluation() {
    if (!evaluationRunId || evaluationLoading) return;
    clearTimeout(evaluationTimer);
    evaluationLoading = true;
    try {
        const result = await api('/course-evaluation/retrieval/' + encodeURIComponent(evaluationRunId));
        renderEvaluation(result);
        if (result.status === 'running') {
            evaluationTimer = setTimeout(refreshEvaluation, 2000);
        }
    } catch (error) {
        $('evaluationStatus').textContent = '获取结果失败：' + error.message
            + '。服务重启后运行编号可能失效，已保存结果仍在磁盘。';
        showError(error);
    } finally {
        evaluationLoading = false;
    }
}

$('startEvaluation').onclick = async () => {
    if (evaluationRunning || busy) return;
    if (!confirm('运行六组48题纯检索评测？使用固定实验索引，不调用Qwen。')) return;
    $('startEvaluation').disabled = true;
    clearTimeout(evaluationTimer);
    try {
        const result = await api('/course-evaluation/retrieval', {method: 'POST'});
        evaluationRunId = result.run_id;
        sessionStorage.setItem('rag_evaluation_run', evaluationRunId);
        renderEvaluation(result);
        if (evaluationRunning) evaluationTimer = setTimeout(refreshEvaluation, 2000);
    } catch (error) {
        showError(error);
        $('startEvaluation').disabled = false;
    }
};

$('refreshEvaluation').onclick = () => {
    if (!evaluationRunId) {
        $('evaluationStatus').textContent = '请先启动评测。';
        return;
    }
    refreshEvaluation();
};

</script>
</body>
</html>'''

if __name__ == '__main__':
    uvicorn.run(
        "main:app",
        host="127.0.0.1",
        # host="0.0.0.0",
        port=8000,
        reload=True,
    )
