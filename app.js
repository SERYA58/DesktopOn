let token = localStorage.getItem("desktopon_token") || "";
let brightnessLoaded = false;

function showToast(text, isErr = false) {
    const t = document.getElementById("toast");
    t.innerText = text;
    t.style.background = isErr ? "#ef4444" : "#22c55e";
    t.style.display = "block";
    setTimeout(() => t.style.display = "none", 2500);
}

function toggleBox(id) {
    const el = document.getElementById(id);
    el.style.display = el.style.display === "none" ? "block" : "none";
}

function switchTab(name, btn) {
    document.querySelectorAll(".tab").forEach(el => el.classList.remove("active"));
    document.querySelectorAll(".nav button").forEach(el => el.classList.remove("active"));
    document.getElementById("tab-" + name).classList.add("active");
    btn.classList.add("active");
}

async function api(url, method = "POST", body = null) {
    const opts = { method, headers: { "X-Token": token, "Content-Type": "application/json" } };
    if (body) opts.body = JSON.stringify(body);
    const res = await fetch(url, opts);
    if (res.status === 401) {
        localStorage.removeItem("desktopon_token");
        location.reload();
        return null;
    }
    return res;
}

async function pairDevice() {
    const code = document.getElementById("totp-input").value.trim();
    if (!code) return;
    const res = await fetch("/api/pair", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code })
    });
    const data = await res.json();
    if (res.ok && data.token) {
        token = data.token;
        localStorage.setItem("desktopon_token", token);
        showToast("✅ Устройство привязано!");
        refreshStatus();
    } else {
        showToast(data.detail || "Ошибка привязки", true);
    }
}

async function loadBrightness() {
    const res = await api("/api/brightness", "GET");
    if (!res || !res.ok) return;
    const data = await res.json();
    if (!data.supported) {
        document.getElementById("brightness-warn").style.display = "block";
        document.getElementById("brightness-slider").disabled = true;
        return;
    }
    const slider = document.getElementById("brightness-slider");
    slider.value = data.brightness;
    document.getElementById("brightness-val").innerText = data.brightness + "%";
}

async function setBrightness(level) {
    await api("/api/brightness", "POST", { level: parseInt(level) });
}

async function refreshStatus() {
    if (!token) {
        document.getElementById("pair-screen").style.display = "block";
        return;
    }
    const res = await api("/api/status", "GET");
    if (!res) return;
    const data = await res.json();

    document.getElementById("pair-screen").style.display = "none";
    document.getElementById("app").style.display = "block";
    document.getElementById("navbar").style.display = "flex";

    if (!brightnessLoaded) {
        brightnessLoaded = true;
        loadBrightness();
    }

    document.getElementById("top-bat").innerText = data.battery;
    document.getElementById("cpu-val").innerText = `${data.cpu}%`;
    document.getElementById("cpu-bar").style.width = `${data.cpu}%`;
    document.getElementById("ram-val").innerText = `${data.ram_text} (${data.ram_percent}%)`;
    document.getElementById("ram-bar").style.width = `${data.ram_percent}%`;

    document.getElementById("gpu-name").innerText = data.gpu.name;
    document.getElementById("gpu-load").innerText = `${data.gpu.load} / ${data.gpu.temp}`;
    document.getElementById("gpu-vram").innerText = data.gpu.vram;

    document.getElementById("sys-os").innerText = data.os;
    document.getElementById("sys-cpu-info").innerText = `${data.cpu_cores} потоков / ${data.cpu_freq}`;
    document.getElementById("sys-uptime").innerText = data.uptime;

    const dList = document.getElementById("disks-list");
    dList.innerHTML = "";
    data.disks.forEach(d => {
        dList.innerHTML += `
            <div class="stat-block">
                <div class="stat-header"><span>Диск ${d.device}</span><span>${d.used} / ${d.total} ГБ (${d.percent}%)</span></div>
                <div class="bar-bg"><div class="bar-fill" style="width:${d.percent}%; background:#10b981;"></div></div>
            </div>`;
    });

    const aList = document.getElementById("apps-list");
    aList.innerHTML = "";
    data.apps.forEach(n => {
        const safeName = n.replace(/'/g, "\\'");
        aList.innerHTML += `
            <div class="item-chip">
                <button class="main-btn" onclick="runApp('${safeName}')">${n}</button>
                <button class="del-btn" onclick="removeItem('apps', '${safeName}')">×</button>
            </div>`;
    });

    const sList = document.getElementById("sites-list");
    sList.innerHTML = "";
    data.sites.forEach(n => {
        const safeName = n.replace(/'/g, "\\'");
        sList.innerHTML += `
            <div class="item-chip">
                <button class="main-btn" onclick="openSite('${safeName}')">${n}</button>
                <button class="del-btn" onclick="removeItem('sites', '${safeName}')">×</button>
            </div>`;
    });

    const pList = document.getElementById("proc-list");
    pList.innerHTML = "";
    data.processes.forEach(p => {
        pList.innerHTML += `<div class="info-row"><span>${p.name} (${p.mem} МБ)</span><button class="btn-danger btn-small" onclick="killProc(${p.pid})">❌</button></div>`;
    });
}

async function addCustomItem(category) {
    const nameEl = document.getElementById(category === "apps" ? "new-app-name" : "new-site-name");
    const valEl = document.getElementById(category === "apps" ? "new-app-path" : "new-site-url");
    if (!nameEl.value.trim() || !valEl.value.trim()) return;

    const res = await api("/api/manage_item", "POST", {
        category, action: "add", name: nameEl.value.trim(), value: valEl.value.trim()
    });
    if (res && res.ok) {
        nameEl.value = "";
        valEl.value = "";
        toggleBox(category === "apps" ? "add-app-box" : "add-site-box");
        showToast("✅ Добавлено");
        refreshStatus();
    }
}

async function removeItem(category, name) {
    if (!confirm(`Удалить «${name}»?`)) return;
    const res = await api("/api/manage_item", "POST", { category, action: "remove", name });
    if (res && res.ok) {
        showToast("🗑 Удалено");
        refreshStatus();
    }
}

async function takeScreenshot() {
    showToast("Снимок экрана...");
    const res = await api("/api/screenshot", "GET");
    if (res && res.ok) {
        const img = document.getElementById("screen-img");
        img.src = URL.createObjectURL(await res.blob());
        img.style.display = "block";
    }
}

async function sendAction(action) {
    const res = await api("/api/action", "POST", { action });
    if (res && res.ok) showToast("✅ Выполнено");
}

function confirmAction(action, text) { if (confirm(text)) sendAction(action); }

async function runApp(name) {
    const res = await api("/api/run_app", "POST", { name });
    if (res && res.ok) showToast("🚀 Запускаю " + name);
}

async function openSite(name) {
    const res = await api("/api/open_site", "POST", { name });
    if (res && res.ok) showToast("🌐 Открыто: " + name);
}

async function killProc(pid) {
    const res = await api("/api/kill", "POST", { pid });
    if (res && res.ok) { showToast("Процесс закрыт"); refreshStatus(); }
}

async function uploadFile() {
    const input = document.getElementById("file-input");
    if (!input.files.length) return;
    const form = new FormData();
    form.append("file", input.files[0]);
    showToast("Загрузка...");
    const res = await fetch("/api/upload", { method: "POST", headers: { "X-Token": token }, body: form });
    const d = await res.json();
    showToast(d.message, !res.ok);
    input.value = "";
}

const pad = document.getElementById("touchpad");
let lastX = 0, lastY = 0;

pad.addEventListener("touchstart", e => {
    lastX = e.touches[0].clientX;
    lastY = e.touches[0].clientY;
});

pad.addEventListener("touchmove", e => {
    e.preventDefault();
    const dx = (e.touches[0].clientX - lastX) * 1.8;
    const dy = (e.touches[0].clientY - lastY) * 1.8;
    lastX = e.touches[0].clientX;
    lastY = e.touches[0].clientY;
    api("/api/mouse", "POST", { type: "move", dx, dy });
});

function mouseClick(button) { api("/api/mouse", "POST", { type: "click", button }); }

function sendText(enter) {
    const inp = document.getElementById("type-text");
    if (!inp.value) return;
    api("/api/mouse", "POST", { type: "text", text: inp.value, enter });
    inp.value = "";
    showToast("Текст отправлен");
}

refreshStatus();
setInterval(() => { if (token) refreshStatus(); }, 4000);