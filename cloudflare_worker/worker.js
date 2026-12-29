/**
 * Cloudflare Worker (Free Tier) for bot-paranormalV2:
 * Bridges Telegram Bot <-> GitHub Actions (v2_generate.yml, v2_publish.yml, v2_daily_ideas.yml)
 * 100% automated flow (no manual Veo/media steps), plus TikTok verification & privacy pages.
 */

const APP_NAME = "document_ai V2 - Documentary Studio";

function htmlPage(title, bodyHtml) {
  const html = `<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>${title} - ${APP_NAME}</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; max-width: 760px; margin: 40px auto; padding: 0 20px; line-height: 1.6; color: #1f2937; background: #f9fafb; }
    h1, h2 { color: #111827; }
    code { background: #e5e7eb; padding: 2px 6px; border-radius: 4px; word-break: break-all; }
    .card { background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 24px; }
  </style>
</head>
<body>
  <div class="card">
    <h1>${title}</h1>
    ${bodyHtml}
    <hr />
    <p><a href="/">Inicio</a> · <a href="/privacy">Política de Privacidad</a> · <a href="/terms">Términos de Servicio</a></p>
  </div>
</body>
</html>`;
  return new Response(html, {
    status: 200,
    headers: { "Content-Type": "text/html; charset=utf-8" },
  });
}

async function handleGet(url, env, isHead = false) {
  if (url.pathname === "/tiktokLpceCBS2MK0oYY72U9DTtui5wwvprXZ3.txt") {
    return new Response("tiktok-developers-site-verification=LpceCBS2MK0oYY72U9DTtui5wwvprXZ3", {
      status: 200,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }

  // TikTok URL-prefix verification under /media/ (optional if TikTok asks to verify /media/ separately)
  if (/^\/media\/tiktok[A-Za-z0-9_-]+\.txt$/.test(url.pathname)) {
    const verifyBody =
      (env && env.TIKTOK_VERIFY_CONTENT) ||
      "tiktok-developers-site-verification=LpceCBS2MK0oYY72U9DTtui5wwvprXZ3";
    return new Response(verifyBody, {
      status: 200,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }

  // Verified-domain media proxy for TikTok Photo Carousel (PULL_FROM_URL) -> serves temporary GitHub Release assets
  const mediaMatch = url.pathname.match(/^\/media\/asset\/([A-Za-z0-9._-]+)\/([A-Za-z0-9._-]+)$/);
  if (mediaMatch && env && env.GITHUB_OWNER && env.GITHUB_REPO) {
    const [, tag, filename] = mediaMatch;
    const ghAssetUrl = `https://github.com/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/releases/download/${tag}/${filename}`;
    const upstream = await fetch(ghAssetUrl, {
      method: isHead ? "HEAD" : "GET",
      redirect: "follow",
      headers: { "User-Agent": "telegram-video-bot-v2-worker" },
    });
    if (!upstream.ok) {
      return new Response("Not Found", { status: upstream.status });
    }
    const ct = filename.toLowerCase().endsWith(".png")
      ? "image/png"
      : filename.toLowerCase().endsWith(".mp4")
        ? "video/mp4"
        : "image/jpeg";
    const headers = new Headers({
      "Content-Type": ct,
      "Cache-Control": "public, max-age=300",
    });
    const cl = upstream.headers.get("Content-Length");
    if (cl) headers.set("Content-Length", cl);
    return new Response(isHead ? null : upstream.body, { status: 200, headers });
  }

  if (url.pathname === "/privacy") {
    return htmlPage(
      "Política de Privacidad",
      `<p><strong>Última actualización:</strong> 2026</p>
      <p>${APP_NAME} es una herramienta de automatización personal operada por su creador para generar y publicar videos documentales con su marca en cuentas propias autorizadas.</p>
      <h2>1. Datos recopilados</h2>
      <p>La aplicación únicamente utiliza los tokens OAuth autorizados de forma explícita por el propietario para subir contenido en formato MP4 y sus metadatos.</p>
      <h2>2. Uso y almacenamiento</h2>
      <p>No recopilamos, vendemos ni compartimos datos de terceros ni de visitantes externos. Las credenciales se almacenan exclusivamente como secretos cifrados en el entorno privado del propietario.</p>
      <h2>3. Revocación</h2>
      <p>El propietario puede revocar el acceso en cualquier momento desde la configuración de seguridad de su cuenta.</p>`
    );
  }

  if (url.pathname === "/terms") {
    return htmlPage(
      "Términos de Servicio",
      `<p><strong>Última actualización:</strong> 2026</p>
      <p>${APP_NAME} es un asistente privado de creación y publicación audiovisual.</p>
      <h2>1. Uso autorizado</h2>
      <p>El propietario utiliza la herramienta para automatizar la edición y distribución de sus propios videos originales y material libre de derechos en plataformas compatibles.</p>
      <h2>2. Responsabilidad del contenido</h2>
      <p>Todo contenido pasa por aprobación previa del propietario antes de enviarse a cualquier plataforma externa.</p>`
    );
  }

  if (url.pathname === "/tiktok/callback") {
    const code = url.searchParams.get("code") || "";
    const error = url.searchParams.get("error_description") || url.searchParams.get("error") || "";
    if (error) {
      return htmlPage("Error de autorización TikTok", `<p>TikTok devolvió un error:</p><p><code>${error}</code></p>`);
    }
    return htmlPage(
      "Autorización de TikTok completada",
      code
        ? `<p>Copia este <strong>code</strong> para intercambiarlo por tu token en PowerShell:</p><p><code>${code}</code></p>`
        : `<p>No se recibió el parámetro <code>code</code> en la URL.</p>`
    );
  }

  return htmlPage(
    APP_NAME,
    `<p>Herramienta automatizada V2 de creación y publicación de videos documentales cortos (9:16) y largos (16:9).</p>
    <ul>
      <li>Estilos: Auto-Director Inteligente, Cinemático (IA + Fotos Reales), Atlas Satelital y Pixel Art Retro 16-bit.</li>
      <li>Aprobación manual previa mediante bot privado de Telegram.</li>
      <li>Distribución automatizada de Videos, Posts con Extracto e Historias en YouTube, Instagram, Facebook y TikTok.</li>
    </ul>`
  );
}

async function tgApi(env, method, body) {
  const res = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return res.json();
}

async function dispatchWorkflow(env, workflowFile, inputs) {
  const branch = env.GITHUB_BRANCH || "main";
  const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/actions/workflows/${workflowFile}/dispatches`;
  const res = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "telegram-video-bot-v2-worker",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref: branch, inputs }),
  });

  if (!res.ok) {
    const errText = await res.text();
    throw new Error(`GitHub dispatch ${res.status}: ${errText}`);
  }
}

async function fetchVideoCatalog(env) {
  const branch = env.GITHUB_BRANCH || "main";
  const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/state/video_catalog.json?ref=${encodeURIComponent(branch)}`;
  const res = await fetch(url, {
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github.raw+json",
      "User-Agent": "telegram-video-bot-v2-worker",
    },
  });
  if (res.status === 404) {
    return [];
  }
  if (!res.ok) {
    throw new Error(`GitHub catalog ${res.status}`);
  }
  const data = await res.json();
  return Array.isArray(data?.videos) ? data.videos : Array.isArray(data) ? data : [];
}

function decodeBase64Utf8(b64) {
  const bin = atob(String(b64 || "").replace(/\s+/g, ""));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}

async function discardVideoInCatalog(env, runId) {
  const branch = env.GITHUB_BRANCH || "main";
  const apiUrl = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/state/video_catalog.json`;
  const headers = {
    Authorization: `Bearer ${env.GITHUB_TOKEN}`,
    Accept: "application/vnd.github+json",
    "User-Agent": "telegram-video-bot-v2-worker",
    "Content-Type": "application/json",
  };
  const rid = String(runId || "").trim();
  for (let attempt = 0; attempt < 3; attempt++) {
    const getRes = await fetch(`${apiUrl}?ref=${encodeURIComponent(branch)}`, { headers });
    if (!getRes.ok) return false;
    const fileObj = await getRes.json();
    const rawJson = decodeBase64Utf8(fileObj.content || "");
    const parsed = JSON.parse(rawJson || "{}");
    const videos = Array.isArray(parsed.videos) ? parsed.videos : Array.isArray(parsed) ? parsed : [];
    let found = false;
    for (const v of videos) {
      if (String(v.run_id || "") === rid) {
        v.discarded = true;
        v.status = "discarded";
        found = true;
        break;
      }
    }
    if (!found) {
      videos.push({ run_id: rid, titulo: `Video ${rid}`, status: "discarded", discarded: true, published: {} });
    }
    const nextPayload = Array.isArray(parsed)
      ? videos
      : { ...parsed, updated_at: new Date().toISOString().slice(0, 19) + "Z", videos };
    const utf8Bytes = new TextEncoder().encode(JSON.stringify(nextPayload, null, 2));
    let bin = "";
    for (let i = 0; i < utf8Bytes.length; i++) bin += String.fromCharCode(utf8Bytes[i]);
    const putRes = await fetch(apiUrl, {
      method: "PUT",
      headers,
      body: JSON.stringify({
        message: `chore: discard video ${rid} [skip ci]`,
        content: btoa(bin),
        sha: fileObj.sha,
        branch,
      }),
    });
    if (putRes.ok) return true;
    if (putRes.status !== 409) return false;
  }
  return false;
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

async function handlePendingCatalog(env, chatId, includePostsAndStories = false) {
  let videos = [];
  try {
    videos = await fetchVideoCatalog(env);
  } catch (err) {
    await tgApi(env, "sendMessage", {
      chat_id: chatId,
      text: `⚠️ No pude leer el catálogo en GitHub (${err.message}).`,
    });
    return;
  }

  const nowMs = Date.now();
  let publishedCount = 0;
  const pending = [];
  for (let i = videos.length - 1; i >= 0; i--) {
    const v = videos[i] || {};
    if (v.discarded || v.status === "discarded") {
      continue;
    }
    const pub = v.published || {};
    const hasPost = Boolean(pub.post_instagram || pub.post_facebook || pub.post_tiktok);
    const hasStory = Boolean(pub.story_instagram || pub.story_facebook || pub.story_tiktok);
    if (v.status === "published") {
      publishedCount++;
      if (!includePostsAndStories || (hasPost && hasStory)) {
        continue;
      }
    }
    const expMs = v.expires_at ? Date.parse(v.expires_at) : 0;
    if (expMs && expMs < nowMs) {
      continue;
    }
    pending.push(v);
  }

  if (pending.length === 0) {
    await tgApi(env, "sendMessage", {
      chat_id: chatId,
      parse_mode: "HTML",
      text:
        `📚 <b>Biblioteca V2</b>\n` +
        `No tienes videos pendientes por publicar.\n` +
        `Total generados: <b>${videos.length}</b> · Publicados completos: <b>${publishedCount}</b>`,
    });
    return;
  }

  const shown = pending.slice(0, 8);
  await tgApi(env, "sendMessage", {
    chat_id: chatId,
    parse_mode: "HTML",
    text:
      `📚 <b>Biblioteca V2 — Videos pendientes (${pending.length})</b>\n` +
      `Total registrados: <b>${videos.length}</b> · Completos: <b>${publishedCount}</b>\n` +
      `Mostrando los <b>${shown.length}</b> más recientes listos para publicar:`,
  });

  for (const v of shown) {
    const rid = String(v.run_id || "");
    const pub = v.published || {};
    const ytMark = pub.youtube ? "✅" : "⬜";
    const fbMark = pub.facebook ? "✅" : "⬜";
    const ttMark = pub.tiktok ? "✅" : "⬜";
    const igMark = pub.instagram ? "✅" : "⬜";
    const expMs = v.expires_at ? Date.parse(v.expires_at) : 0;
    const daysLeft = expMs ? Math.max(0, Math.ceil((expMs - nowMs) / 86400000)) : 90;
    const dur = Math.round(Number(v.duration_seconds || 0));
    const mins = Math.floor(dur / 60);
    const secs = String(dur % 60).padStart(2, "0");

    const buttons = [
      [{ text: "📅 Programar secuencia (08:30 · 14:30 · 19:30)", callback_data: `sched:${rid}` }],
    ];
    const missing = [];
    if (!pub.youtube) missing.push({ text: "📺 YT", callback_data: `pub:${rid}:youtube` });
    if (!pub.facebook) missing.push({ text: "📘 FB", callback_data: `pub:${rid}:facebook` });
    if (!pub.tiktok) missing.push({ text: "🎵 TT", callback_data: `pub:${rid}:tiktok` });
    if (!pub.instagram) missing.push({ text: "📸 IG", callback_data: `pub:${rid}:instagram` });
    if (missing.length > 1) {
      buttons.push([{ text: "✅ Publicar Video en todas", callback_data: `pub:${rid}:all` }]);
    }
    if (missing.length > 0) {
      buttons.push(missing);
    }
    buttons.push([
      { text: "📰 Post Extracto", callback_data: `pub:${rid}:posts` },
      { text: "📲 Historias 24h", callback_data: `pub:${rid}:stories` },
    ]);
    buttons.push([{ text: "❌ Descartar", callback_data: `pub:${rid}:cancel` }]);

    const postMark = pub.post_instagram || pub.post_facebook || pub.post_tiktok ? "✅" : "⬜";
    const storyMark = pub.story_instagram || pub.story_facebook || pub.story_tiktok ? "✅" : "⬜";

    await tgApi(env, "sendMessage", {
      chat_id: chatId,
      parse_mode: "HTML",
      text:
        `🎬 <b>${escapeHtml(v.titulo || v.topic || "Sin título")}</b>\n` +
        `• ${escapeHtml(v.video_format || "short")} · ${escapeHtml(v.visual_style || "")} · ${mins}m ${secs}s\n` +
        (v.archetype_label ? `• ${escapeHtml(v.archetype_label)}\n` : "") +
        `• Video: YT ${ytMark} · FB ${fbMark} · TT ${ttMark} · IG ${igMark}\n` +
        `• Extras: Post ${postMark} · Story ${storyMark}\n` +
        `• ⏳ Artifact disponible: <b>${daysLeft} días</b> · ID <code>${escapeHtml(rid)}</code>`,
      reply_markup: { inline_keyboard: buttons },
    });
  }
}

async function handleMessage(env, message) {
  const chatId = String(message.chat.id);
  if (chatId !== String(env.ALLOWED_CHAT_ID)) {
    return;
  }

  const text = (message.text || "").trim();
  if (!text) return;

  if (text === "/start" || text === "/help") {
    await tgApi(env, "sendMessage", {
      chat_id: chatId,
      parse_mode: "HTML",
      text:
        "🎬 <b>document_ai V2 — Bot Automatizado</b>\n\n" +
        "Envía el tema directamente o usa:\n" +
        "<code>/crear La Zona del Silencio (Mapimí, Durango, desde 1970)</code>\n" +
        "<code>/ideas</code> — Recibe 3 temas verificados de tu nicho listos para generar con 1 toque\n" +
        "<code>/pendientes</code> — Ver videos pendientes por subir\n" +
        "<code>/social</code> — Ver episodios pendientes de Post o Historia 24h (para publicar en otro horario)\n" +
        "<code>/cola</code> — Ver publicaciones programadas automáticamente\n" +
        "<code>/cancelar_cola RUN_ID</code> — Cancelar un video de la cola automática\n" +
        "<code>/stats</code> — Reporte de estadísticas (YouTube, Instagram y Facebook)\n\n" +
        "El bot crea el guion, la voz única, los visuales bloqueados por bioma, mapas 3D Atlas, subtítulos y portada automáticamente, y te envía la vista previa para aprobar y publicar.",
    });
    return;
  }

  if (text.startsWith("/stats")) {
    await tgApi(env, "sendMessage", {
      chat_id: chatId,
      parse_mode: "HTML",
      text: "📊 Consultando estadísticas en YouTube, Instagram y Facebook...",
    });
    await dispatchWorkflow(env, "v2_stats.yml", {
      chat_id: chatId,
    });
    return;
  }

  if (text.startsWith("/cola")) {
    await tgApi(env, "sendMessage", {
      chat_id: chatId,
      parse_mode: "HTML",
      text: "📅 Consultando tu cola automática de publicaciones...",
    });
    await dispatchWorkflow(env, "v2_publish_scheduler.yml", {
      action: "list",
      run_id: "",
      chat_id: chatId,
    });
    return;
  }

  if (text.startsWith("/cancelar_cola")) {
    const rid = text.replace(/^\/cancelar_cola(@\w+)?/i, "").trim();
    if (!rid) {
      await tgApi(env, "sendMessage", {
        chat_id: chatId,
        parse_mode: "HTML",
        text: "Indica el Run ID a cancelar. Ejemplo: <code>/cancelar_cola 24361665528</code>",
      });
      return;
    }
    await tgApi(env, "sendMessage", {
      chat_id: chatId,
      parse_mode: "HTML",
      text: `🗑️ Cancelando envíos programados de <code>${escapeHtml(rid)}</code>...`,
    });
    await dispatchWorkflow(env, "v2_publish_scheduler.yml", {
      action: "cancel",
      run_id: rid,
      chat_id: chatId,
    });
    return;
  }

  if (text.startsWith("/social")) {
    await handlePendingCatalog(env, chatId, true);
    return;
  }

  if (text.startsWith("/pendientes") || text.startsWith("/catalogo")) {
    await handlePendingCatalog(env, chatId, false);
    return;
  }

  if (text.startsWith("/ideas")) {
    const focus = text.replace(/^\/ideas(@\w+)?/i, "").trim();
    await tgApi(env, "sendMessage", {
      chat_id: chatId,
      parse_mode: "HTML",
      text: "💡 Generando ideas diarias verificadas de tu nicho... te llegarán en unos segundos.",
    });
    await dispatchWorkflow(env, "v2_daily_ideas.yml", {
      chat_id: chatId,
      focus,
      count: "3",
    });
    return;
  }

  const topic = text.startsWith("/crear") ? text.replace(/^\/crear(@\w+)?/i, "").trim() : text;
  if (!topic) {
    await tgApi(env, "sendMessage", {
      chat_id: chatId,
      text: "Escribe un tema después de /crear. Ejemplo: /crear El Charro Negro en el México colonial",
    });
    return;
  }

  await tgApi(env, "sendMessage", {
    chat_id: chatId,
    parse_mode: "HTML",
    text: `📝 <b>Paso 1/2 — Elige modo y formato (V2)</b>\n<b>Tema:</b> ${topic}`,
    reply_markup: {
      inline_keyboard: [
        [
          { text: "⚡ Todo Auto · Corto 9:16", callback_data: "go:auto:short:auto" },
          { text: "⚡ Todo Auto · Largo 16:9", callback_data: "go:auto:long:auto" },
        ],
        [
          { text: "🔥 Micro 35–45s (FB/TT) · Auto", callback_data: "go:auto:micro:auto" },
        ],
        [
          { text: "✨ Guion Auto (elegir visual) · 9:16", callback_data: "tone:auto:short" },
          { text: "✨ Guion Auto (elegir visual) · 16:9", callback_data: "tone:auto:long" },
        ],
        [
          { text: "🕵️ Thriller Expediente · 9:16", callback_data: "tone:expediente:short" },
          { text: "⏱️ Bitácora Crónica · 9:16", callback_data: "tone:cronica:short" },
        ],
        [
          { text: "🧪 Ensayo Paradoja · 9:16", callback_data: "tone:ciencia:short" },
          { text: "🏛️ Efecto Dominó · 9:16", callback_data: "tone:civilizacion:short" },
        ],
        [
          { text: "📜 Códice Mito · 9:16", callback_data: "tone:mito:short" },
          { text: "🖼️ Retrato Icono · 9:16", callback_data: "tone:retrato:short" },
        ],
        [{ text: "❌ Cancelar", callback_data: "tone:cancel:0" }],
      ],
    },
  });
}

async function handleCallback(env, callback) {
  const chatId = String(callback.message?.chat?.id || "");
  if (chatId !== String(env.ALLOWED_CHAT_ID)) {
    return;
  }

  const data = callback.data || "";
  const parts = data.split(":");
  const messageId = callback.message.message_id;

  // Step 1 -> Step 2: choose visual style
  if (parts.length === 3 && parts[0] === "tone") {
    const [, narrativeTone, videoFormat] = parts;
    if (narrativeTone === "cancel") {
      await tgApi(env, "answerCallbackQuery", { callback_query_id: callback.id, text: "Cancelado" });
      await tgApi(env, "editMessageText", {
        chat_id: chatId,
        message_id: messageId,
        text: "🗑️ Solicitud cancelada.",
        reply_markup: { inline_keyboard: [] },
      });
      return;
    }

    const msgText = callback.message.text || "";
    const match = msgText.match(/Tema:\s*(.+)$/s);
    const topic = (match ? match[1] : "").trim();
    if (!topic) {
      await tgApi(env, "answerCallbackQuery", { callback_query_id: callback.id, text: "Tema no encontrado" });
      return;
    }

    await tgApi(env, "answerCallbackQuery", { callback_query_id: callback.id });
    const toneNames = {
      auto: "✨ Auto-Director (Deep Research)",
      tecnico: "🔬 Técnico",
      mistico: "🔮 Místico",
      expediente: "🕵️ Thriller In Media Res",
      cronica: "⏱️ Bitácora Minuto a Minuto",
      ciencia: "🧪 Ensayo de Paradoja",
      civilizacion: "🏛️ Efecto Dominó",
      mito: "📜 Códice Vivo (Mito)",
      retrato: "🖼️ Retrato de un Símbolo",
    };
    const toneLabel = toneNames[narrativeTone] || narrativeTone;
    const fmtLabel = videoFormat === "long" ? "Largo 16:9" : "Corto 9:16";
    await tgApi(env, "editMessageText", {
      chat_id: chatId,
      message_id: messageId,
      parse_mode: "HTML",
      text: `🎨 <b>Paso 2/2 — Elige estilo visual (V2)</b>\n<b>Config:</b> ${toneLabel} · ${fmtLabel}\n<b>Tema:</b> ${topic}`,
      reply_markup: {
        inline_keyboard: [
          [
            { text: "✨ Visual Auto (Recomendado)", callback_data: `go:${narrativeTone}:${videoFormat}:auto` },
          ],
          [
            { text: "🎬 Cinemático (IA + Fotos Reales)", callback_data: `go:${narrativeTone}:${videoFormat}:cinematic` },
            { text: "🗺️ Atlas Satelital", callback_data: `go:${narrativeTone}:${videoFormat}:atlas` },
          ],
          [
            { text: "🕹️ Pixel Art 16-bit", callback_data: `go:${narrativeTone}:${videoFormat}:retro16` },
            { text: "❌ Cancelar", callback_data: "tone:cancel:0" },
          ],
        ],
      },
    });
    return;
  }

  // Step 2: dispatch V2 cloud build workflow (100% automated)
  if ((parts.length === 4 && parts[0] === "go") || (parts.length === 3 && parts[0] === "gen")) {
    const narrativeTone = parts[0] === "go" ? parts[1] : "tecnico";
    const videoFormat = parts[0] === "go" ? parts[2] : parts[1];
    const visualStyle = parts[0] === "go" ? parts[3] : parts[2];

    if (videoFormat === "cancel") {
      await tgApi(env, "answerCallbackQuery", { callback_query_id: callback.id, text: "Cancelado" });
      await tgApi(env, "editMessageText", {
        chat_id: chatId,
        message_id: messageId,
        text: "🗑️ Solicitud cancelada.",
        reply_markup: { inline_keyboard: [] },
      });
      return;
    }

    const msgText = callback.message.text || "";
    const match = msgText.match(/Tema:\s*(.+)$/s);
    const topic = (match ? match[1] : "").trim();
    if (!topic) {
      await tgApi(env, "answerCallbackQuery", { callback_query_id: callback.id, text: "Tema no encontrado" });
      return;
    }

    const ttsProvider = (env.DEFAULT_TTS_PROVIDER || "gemini").trim().toLowerCase();

    await tgApi(env, "answerCallbackQuery", {
      callback_query_id: callback.id,
      text: `Iniciando V2 (${visualStyle} · ${videoFormat})...`,
    });

    await tgApi(env, "editMessageText", {
      chat_id: chatId,
      message_id: messageId,
      parse_mode: "HTML",
      text: `🚀 <b>Enviado a GitHub Actions V2</b>\n<b>Tema:</b> <i>${topic}</i>\n<b>Tono:</b> ${narrativeTone} · <b>Formato:</b> ${videoFormat} · <b>Estilo:</b> ${visualStyle}\nTe avisaré con la vista previa y el copy completo para aprobar.`,
      reply_markup: { inline_keyboard: [] },
    });

    await dispatchWorkflow(env, "v2_generate.yml", {
      topic,
      chat_id: chatId,
      video_format: videoFormat,
      visual_style: visualStyle,
      narrative_tone: narrativeTone,
      tts_provider: ttsProvider,
    });
    return;
  }

  // Handle automated sequence scheduling button ("sched:<run_id>")
  if (parts.length === 2 && parts[0] === "sched") {
    const rid = parts[1];
    await tgApi(env, "answerCallbackQuery", {
      callback_query_id: callback.id,
      text: "Programando secuencia automática...",
    });
    await tgApi(env, "sendMessage", {
      chat_id: chatId,
      parse_mode: "HTML",
      text: `📅 Programando secuencia automática (Short: 08:30/19:30 · Largo: 14:30) para <code>${escapeHtml(rid)}</code>...`,
    });
    await dispatchWorkflow(env, "v2_publish_scheduler.yml", {
      action: "enqueue",
      run_id: rid,
      chat_id: chatId,
    });
    return;
  }

  // Handle publish approval buttons
  if (parts.length !== 3 || parts[0] !== "pub") {
    await tgApi(env, "answerCallbackQuery", { callback_query_id: callback.id });
    return;
  }

  const [, runId, platforms] = parts;
  await tgApi(env, "answerCallbackQuery", {
    callback_query_id: callback.id,
    text: platforms === "cancel" ? "Video descartado" : `Publicando en ${platforms}...`,
  });

  const hasCaption = Boolean(callback.message && callback.message.caption);
  const editMethod = hasCaption ? "editMessageCaption" : "editMessageText";
  const textField = hasCaption ? "caption" : "text";

  if (platforms === "cancel") {
    const ok = await discardVideoInCatalog(env, runId).catch(() => false);
    await tgApi(env, editMethod, {
      chat_id: chatId,
      message_id: messageId,
      [textField]: ok
        ? `🗑️ Video V2 descartado (Run ID: ${runId}). Eliminado al instante de /pendientes y /social.`
        : `🗑️ Video V2 descartado (Run ID: ${runId}). Procesando en cola...`,
      reply_markup: { inline_keyboard: [] },
    });
    if (!ok) {
      await dispatchWorkflow(env, "v2_publish_scheduler.yml", {
        action: "discard",
        run_id: runId,
        chat_id: chatId,
      });
    }
    return;
  }

  // Keep the inline buttons alive so the user can trigger Video, Post Extracto, and Stories at DIFFERENT times!
  const existingKeyboard = (callback.message && callback.message.reply_markup) || undefined;
  const origContent = (hasCaption ? callback.message.caption : callback.message.text) || "";
  const cleanBase = origContent.replace(/\n\n⏳ Última acción enviada:.+$/s, "");
  const updatedContent = `${cleanBase}\n\n⏳ Última acción enviada: ${platforms} (Run ID: ${runId})`.slice(
    0,
    hasCaption ? 1000 : 3900,
  );

  await tgApi(env, editMethod, {
    chat_id: chatId,
    message_id: messageId,
    [textField]: updatedContent,
    reply_markup: existingKeyboard,
  });

  await dispatchWorkflow(env, "v2_publish.yml", {
    run_id: runId,
    platforms,
    chat_id: chatId,
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" || request.method === "HEAD") {
      return handleGet(url, env, request.method === "HEAD");
    }

    if (request.method !== "POST") {
      return new Response("OK", { status: 200 });
    }

    const secretHeader = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
    if (env.TELEGRAM_SECRET_TOKEN && secretHeader !== env.TELEGRAM_SECRET_TOKEN) {
      return new Response("Unauthorized", { status: 401 });
    }

    try {
      const update = await request.json();
      if (update.message) {
        await handleMessage(env, update.message);
      } else if (update.callback_query) {
        await handleCallback(env, update.callback_query);
      }
    } catch (err) {
      console.error("Worker V2 error:", err);
    }

    return new Response("OK", { status: 200 });
  },

  // Optional Cloudflare Cron Trigger (Settings -> Triggers -> Cron Triggers, e.g. "*/20 * * * *")
  // Dispatches v2_publish_scheduler.yml instantly with zero GitHub Actions cron queue delay!
  async scheduled(_event, env, ctx) {
    ctx.waitUntil(
      dispatchWorkflow(env, "v2_publish_scheduler.yml", {
        action: "run_due",
        run_id: "",
        chat_id: "",
      }).catch((err) => console.error("Scheduled dispatch error:", err))
    );
  },
};
