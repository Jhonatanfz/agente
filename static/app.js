const baseUrl = window.location.origin;
const messagesEl = document.getElementById('messages');
const messageInput = document.getElementById('messageInput');
const sendButton = document.getElementById('sendButton');
const resetButton = document.getElementById('resetButton');
const mobileResetButton = document.getElementById('mobileResetButton');
const statusPill = document.getElementById('statusPill');
const statusText = document.getElementById('statusText');
const toolsList = document.getElementById('toolsList');
const brandName = document.getElementById('brandName');

const SESSION_KEY = 'bitacora_session_id';
const HISTORY_KEY = 'bitacora_chat_history';
const MAX_HISTORY = 20;

const EXAMPLE_PROMPTS = [
    {
        tag: 'EVENTO + CLIMA',
        text: 'Agenda una reunión de trabajo el viernes a las 3 pm en Medellín'
    },
    {
        tag: 'VUELOS',
        text: 'Busca vuelos de Medellín a Cancún el 20 de diciembre de 2026 en COP'
    },
    {
        tag: 'ACTIVIDADES',
        text: '¿Qué sitios turísticos y planes recomiendas para hacer en Cartagena?'
    },
    {
        tag: 'DIVISAS',
        text: 'Si un viaje cuesta 250 dólares, ¿cuánto es en pesos colombianos?'
    }
];

function generateSessionId() {
    if (window.crypto && typeof window.crypto.randomUUID === 'function') {
        return window.crypto.randomUUID();
    }
    return `sess_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

function getOrCreateSessionId() {
    try {
        let id = localStorage.getItem(SESSION_KEY);
        if (!id) {
            id = generateSessionId();
            localStorage.setItem(SESSION_KEY, id);
        }
        return id;
    } catch (_) {
        return generateSessionId();
    }
}

function loadHistory() {
    try {
        const raw = sessionStorage.getItem(HISTORY_KEY);
        const parsed = raw ? JSON.parse(raw) : [];
        return Array.isArray(parsed) ? parsed.slice(-MAX_HISTORY) : [];
    } catch (_) {
        return [];
    }
}

function saveHistory() {
    try {
        sessionStorage.setItem(HISTORY_KEY, JSON.stringify(conversationHistory.slice(-MAX_HISTORY)));
    } catch (_) {}
}

let sessionId = getOrCreateSessionId();
let conversationHistory = loadHistory();

function escapeHtml(text) {
    return String(text)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

function isSafeCalendarUrl(url) {
    try {
        const parsed = new URL(url);
        return parsed.protocol === 'https:' && parsed.hostname === 'calendar.google.com';
    } catch (_) {
        return false;
    }
}

function formatInlineSafe(text) {
    let html = escapeHtml(text);

    // Dejo pasar solo <br> porque a veces el modelo lo mete dentro de tablas
    html = html.replace(/&lt;br\s*\/?&gt;/gi, '<br>');

    // Links en formato markdown [texto](url)
    html = html.replace(
        /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
        (_, label, url) => `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`
    );

    // Código inline
    html = html.replace(/`([^`\n]+)`/g, '<code>$1</code>');

    // Negrita
    html = html.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');

    // Cursiva
    html = html.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');

    // Links sueltos que no hayan quedado ya dentro de un href
    const urlRegex = /(^|[\s(>])(https?:\/\/(?:www\.)?[\w\-@:%._\+~#=]{1,256}\.[a-zA-Z0-9()]{1,6}\b(?:[\w\-@:%_\+.~#?&//=]*))/g;
    html = html.replace(urlRegex, (match, prefix, url) => {
        const cleanUrl = url.replace(/[.,;)]+$/, '');
        const trailing = url.slice(cleanUrl.length);
        const label = cleanUrl.replace(/^https?:\/\//, '').replace(/\/$/, '');
        return `${prefix}<a href="${cleanUrl}" target="_blank" rel="noopener noreferrer">${label}</a>${trailing}`;
    });

    return html;
}

function splitTableRow(line) {
    let trimmed = line.trim();
    if (trimmed.startsWith('|')) trimmed = trimmed.slice(1);
    if (trimmed.endsWith('|')) trimmed = trimmed.slice(0, -1);
    return trimmed.split('|').map(cell => cell.trim());
}

function isTableSeparator(line) {
    return /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(line);
}

function renderMarkdownSafe(text) {
    const lines = String(text).replace(/\r\n/g, '\n').split('\n');
    const out = [];
    let i = 0;

    while (i < lines.length) {
        const line = lines[i];
        const trimmed = line.trim();

        if (!trimmed) {
            i++;
            continue;
        }

        // Tablas
        if (line.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
            const headers = splitTableRow(line);
            i += 2;
            const rows = [];
            while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
                rows.push(splitTableRow(lines[i]));
                i++;
            }
            const ths = headers.map(h => `<th>${formatInlineSafe(h)}</th>`).join('');
            const trs = rows.map(row => {
                const tds = headers.map((_, idx) => `<td>${formatInlineSafe(row[idx] || '')}</td>`).join('');
                return `<tr>${tds}</tr>`;
            }).join('');
            out.push(
                `<div class="md-table-wrap"><table class="md-table"><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table></div>`
            );
            continue;
        }

        // Línea separadora
        if (/^([-*_]){3,}$/.test(trimmed)) {
            out.push('<hr class="md-hr">');
            i++;
            continue;
        }

        // Títulos
        const hMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
        if (hMatch) {
            const tag = hMatch[1].length <= 2 ? 'h3' : 'h4';
            out.push(`<${tag} class="md-h">${formatInlineSafe(hMatch[2])}</${tag}>`);
            i++;
            continue;
        }

        // Lista con viñetas
        if (/^[-*•]\s+/.test(trimmed)) {
            const items = [];
            while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
                items.push(`<li>${formatInlineSafe(lines[i].trim().replace(/^[-*•]\s+/, ''))}</li>`);
                i++;
            }
            out.push(`<ul class="md-list">${items.join('')}</ul>`);
            continue;
        }

        // Lista numerada
        if (/^\d+\.\s+/.test(trimmed)) {
            const items = [];
            while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
                items.push(`<li>${formatInlineSafe(lines[i].trim().replace(/^\d+\.\s+/, ''))}</li>`);
                i++;
            }
            out.push(`<ol class="md-list">${items.join('')}</ol>`);
            continue;
        }

        // Todo lo demás lo junto en un párrafo hasta que arranque otro bloque
        const paraLines = [];
        while (i < lines.length) {
            const cur = lines[i];
            const curTrim = cur.trim();
            if (
                !curTrim ||
                /^([-*_]){3,}$/.test(curTrim) ||
                /^(#{1,4})\s+/.test(curTrim) ||
                /^[-*•]\s+/.test(curTrim) ||
                /^\d+\.\s+/.test(curTrim) ||
                (cur.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
            ) {
                break;
            }
            paraLines.push(formatInlineSafe(cur));
            i++;
        }
        if (paraLines.length > 0) {
            out.push(`<p class="md-p">${paraLines.join('<br>')}</p>`);
        }
    }

    return out.join('');
}

function calendarCardHtml(url) {
    if (!isSafeCalendarUrl(url)) return '';
    let titulo = '';
    let fechaStr = '';
    let ubicacion = '';

    try {
        const p = new URLSearchParams(new URL(url).search);
        titulo = p.get('text') || '';
        ubicacion = p.get('location') || '';
        const dates = p.get('dates') || '';
        if (dates) {
            const raw = dates.split('/')[0];
            const iso = raw.replace(
                /(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})/,
                '$1-$2-$3T$4:$5:$6'
            );
            const d = new Date(iso);
            if (!isNaN(d)) {
                fechaStr = d.toLocaleString('es-CO', {
                    weekday: 'long',
                    day: 'numeric',
                    month: 'long',
                    hour: '2-digit',
                    minute: '2-digit'
                });
            }
        }
    } catch (_) {}

    const safeHref = escapeHtml(url);
    return `
        <div class="cal-card">
            <div class="cal-card-header"><span>Evento de Google Calendar</span></div>
            <div class="cal-card-body">
                ${titulo ? `<div class="cal-title">${escapeHtml(titulo)}</div>` : ''}
                ${fechaStr ? `<div class="cal-meta">Fecha: ${escapeHtml(fechaStr)}</div>` : ''}
                ${ubicacion ? `<div class="cal-meta">Lugar: ${escapeHtml(ubicacion)}</div>` : ''}
            </div>
            <div class="cal-card-footer">
                <a class="cal-btn" href="${safeHref}" target="_blank" rel="noopener noreferrer">Agregar a Google Calendar</a>
            </div>
        </div>`;
}

function traceBarHtml(meta) {
    if (!meta) return '';
    const chips = [];
    const isMulti = meta.flujo === 'multi_agente';

    if (Array.isArray(meta.agentes_usados) && meta.agentes_usados.length > 0) {
        const label = isMulti
            ? `Multi-agente: ${meta.agentes_usados.join(' -> ')}`
            : meta.agentes_usados.join(', ');
        chips.push(`<span class="trace-chip ${isMulti ? 'multi' : ''}">${escapeHtml(label)}</span>`);
    }

    if (Array.isArray(meta.herramientas_usadas) && meta.herramientas_usadas.length > 0) {
        for (const tool of meta.herramientas_usadas) {
            chips.push(`<span class="trace-chip tool">${escapeHtml(tool)}</span>`);
        }
    }

    if (typeof meta.tiempo_ms === 'number') {
        const secs = (meta.tiempo_ms / 1000).toFixed(1);
        chips.push(`<span class="trace-chip time">${secs}s</span>`);
    }

    if (chips.length === 0) return '';
    return `<div class="trace-bar">${chips.join('')}</div>`;
}

function renderWelcome() {
    const box = document.createElement('div');
    box.id = 'welcomeBox';
    box.className = 'welcome-box';
    box.innerHTML = `
        <div class="welcome-title">Hola, soy Bitácora</div>
        <div class="welcome-desc">
            Te ayudo a organizar tu día a día, tus viajes y vacaciones: agenda citas o recordatorios con el clima del lugar,
            busca vuelos, descubre planes en cualquier ciudad, calcula fechas, convierte horarios y divisas o haz cuentas rápidas.
            Elige un ejemplo o escríbeme lo que necesites:
        </div>
        <div class="quick-prompts"></div>
    `;

    const grid = box.querySelector('.quick-prompts');
    for (const item of EXAMPLE_PROMPTS) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'quick-btn';
        btn.innerHTML = `
            <span class="quick-tag">${escapeHtml(item.tag)}</span>
            <span class="quick-text">${escapeHtml(item.text)}</span>
        `;
        btn.addEventListener('click', () => {
            messageInput.value = item.text;
            sendMessage();
        });
        grid.appendChild(btn);
    }

    messagesEl.appendChild(box);
}

function removeWelcome() {
    const welcome = document.getElementById('welcomeBox');
    if (welcome) welcome.remove();
}

function addMessage(text, role, calendarUrl = null, meta = null) {
    removeWelcome();
    const row = document.createElement('div');
    row.className = `msg-row ${role === 'user' ? 'user' : 'assistant'}`;

    const el = document.createElement('div');
    el.className = `message-bubble ${role === 'user' ? 'message-user' : 'message-assistant'}`;

    if (role === 'assistant') {
        el.innerHTML = `<div class="msg-content">${renderMarkdownSafe(text)}</div>`;
        if (calendarUrl) el.innerHTML += calendarCardHtml(calendarUrl);
        if (meta) el.innerHTML += traceBarHtml(meta);
    } else {
        el.textContent = text;
    }

    row.appendChild(el);
    messagesEl.appendChild(row);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return row;
}

function addTypingIndicator() {
    removeWelcome();
    const row = document.createElement('div');
    row.className = 'msg-row assistant';
    row.innerHTML = `
        <div class="message-bubble message-assistant">
            <div class="typing-bubble">
                <span>Consultando herramientas</span>
                <span class="typing-dots"><span></span><span></span><span></span></span>
            </div>
        </div>
    `;
    messagesEl.appendChild(row);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return row;
}

function restoreMessages() {
    if (conversationHistory.length === 0) {
        renderWelcome();
        return;
    }
    for (const item of conversationHistory) {
        addMessage(item.content, item.role, item.calendar_url || null, item.meta || null);
    }
}

async function checkHealth() {
    try {
        const res = await fetch(`${baseUrl}/health/detail`);
        if (!res.ok) throw new Error('offline');
        const data = await res.json();

        if (data.agente && brandName) {
            brandName.textContent = data.agente;
        }

        const tools = Array.isArray(data.herramientas) ? data.herramientas : [];
        const provider = (data.proveedor || 'LLM').toUpperCase();

        if (data.llm_configurado === false) {
            statusPill.className = 'status-pill warn';
            statusText.textContent = `Falta GROQ_API_KEY · ${tools.length} tools`;
        } else {
            statusPill.className = 'status-pill online';
            statusText.textContent = `En línea · ${provider} · ${tools.length} tools`;
        }

        if (toolsList) {
            toolsList.innerHTML = tools.length > 0
                ? tools.map(t => `<span class="tool-item">${escapeHtml(t)}</span>`).join('')
                : '<span class="tool-item muted">Sin herramientas</span>';
        }
    } catch (_) {
        statusPill.className = 'status-pill offline';
        statusText.textContent = 'Sin conexión con el servidor';
        if (toolsList) {
            toolsList.innerHTML = '<span class="tool-item muted">No disponible</span>';
        }
    }
}

async function resetConversation() {
    const previousSession = sessionId;
    conversationHistory = [];
    messagesEl.innerHTML = '';
    renderWelcome();
    sessionId = generateSessionId();

    try {
        localStorage.setItem(SESSION_KEY, sessionId);
        sessionStorage.removeItem(HISTORY_KEY);
    } catch (_) {}

    try {
        await fetch(`${baseUrl}/chat/${encodeURIComponent(previousSession)}`, {
            method: 'DELETE'
        });
    } catch (_) {}

    messageInput.focus();
}

async function sendMessage() {
    const message = messageInput.value.trim();
    if (!message || sendButton.disabled) return;

    // Mando el historial desde el navegador porque en Vercel la RAM se pierde entre invocaciones
    const historyPayload = conversationHistory
        .slice(-MAX_HISTORY)
        .map(({ role, content }) => ({
            role,
            content: String(content || '').trim().slice(0, 3500)
        }))
        .filter(item => (item.role === 'user' || item.role === 'assistant') && item.content.length > 0);

    addMessage(message, 'user');
    messageInput.value = '';
    sendButton.disabled = true;
    const typingEl = addTypingIndicator();

    try {
        const response = await fetch(`${baseUrl}/chat`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                mensaje: message,
                session_id: sessionId,
                historial: historyPayload
            })
        });

        if (!response.ok) {
            let errorMsg = 'Error en la comunicación con el agente';
            try {
                const errData = await response.json();
                const detail = errData.detail ?? errData.error;
                if (typeof detail === 'string') {
                    errorMsg = detail;
                } else if (Array.isArray(detail)) {
                    errorMsg = detail
                        .map(item => (typeof item === 'string' ? item : (item?.msg || JSON.stringify(item))))
                        .join(' | ');
                } else if (detail && typeof detail === 'object') {
                    errorMsg = detail.message || JSON.stringify(detail);
                }
            } catch (_) {
                const text = await response.text();
                if (text) errorMsg = text;
            }
            throw new Error(errorMsg);
        }

        const data = await response.json();
        typingEl.remove();

        const calendarUrl = data.calendar_url || null;
        const meta = {
            flujo: data.flujo,
            agentes_usados: data.agentes_usados || [],
            herramientas_usadas: data.herramientas_usadas || [],
            tiempo_ms: data.tiempo_ms
        };
        addMessage(data.respuesta, 'assistant', calendarUrl, meta);

        conversationHistory.push({ role: 'user', content: message });
        conversationHistory.push({
            role: 'assistant',
            content: data.respuesta,
            calendar_url: calendarUrl,
            meta
        });
        if (conversationHistory.length > MAX_HISTORY) {
            conversationHistory = conversationHistory.slice(-MAX_HISTORY);
        }
        saveHistory();
    } catch (err) {
        typingEl.remove();
        addMessage(`Error: ${err.message}`, 'assistant');
    } finally {
        sendButton.disabled = false;
        messageInput.focus();
    }
}

restoreMessages();
checkHealth();
sendButton.addEventListener('click', sendMessage);
resetButton.addEventListener('click', resetConversation);
if (mobileResetButton) {
    mobileResetButton.addEventListener('click', resetConversation);
}
messageInput.addEventListener('keypress', e => {
    if (e.key === 'Enter') {
        e.preventDefault();
        sendMessage();
    }
});
