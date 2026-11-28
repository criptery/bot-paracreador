/**
 * Cloudflare Worker (Free Tier) bridging Telegram Bot <-> GitHub Actions.
 *
 * Required Worker Secrets / Env Vars:
 * - TELEGRAM_BOT_TOKEN: Bot token from @BotFather
 * - TELEGRAM_SECRET_TOKEN: Random secret set in setWebhook(secret_token)
 * - ALLOWED_CHAT_ID: Your numeric Telegram chat/user ID
 * - GITHUB_TOKEN: GitHub PAT with `actions:write` / `repo` scope
 * - GITHUB_OWNER: Your GitHub username or org
 * - GITHUB_REPO: Repository name
 * - GITHUB_BRANCH: Target branch (default: main)
 */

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
      "User-Agent": "telegram-video-bot-worker",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref: branch, inputs }),
  });

  if (!res.ok) {
    const errText = await res.text();
    throw new Error(`GitHub dispatch ${res.status}: ${errText}`);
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
        "👻 <b>Bot Generador Retro Pixel Art (Shorts/TikTok/FB)</b>\n\n" +
        "Envía el tema directamente o usa:\n" +
        "<code>/crear El misterio del faro de Flannan</code>\n\n" +
        "Cuando el video esté listo te lo enviaré aquí con botones para aprobar antes de publicar.",
    });
    return;
  }

  const topic = text.startsWith("/crear") ? text.replace(/^\/crear(@\w+)?/i, "").trim() : text;
  if (!topic) {
    await tgApi(env, "sendMessage", {
      chat_id: chatId,
      text: "Escribe un tema después de /crear. Ejemplo: /crear La casa de Amityville",
    });
    return;
  }

  await dispatchWorkflow(env, "generate_video.yml", {
    topic,
    chat_id: chatId,
  });

  await tgApi(env, "sendMessage", {
    chat_id: chatId,
    parse_mode: "HTML",
    text: `🚀 <b>Solicitud enviada a GitHub Actions</b>\nTema: <i>${topic}</i>\nTe avisaré con la vista previa en unos minutos.`,
  });
}

async function handleCallback(env, callback) {
  const chatId = String(callback.message?.chat?.id || "");
  if (chatId !== String(env.ALLOWED_CHAT_ID)) {
    return;
  }

  const data = callback.data || "";
  const parts = data.split(":");
  if (parts.length !== 3 || parts[0] !== "pub") {
    await tgApi(env, "answerCallbackQuery", { callback_query_id: callback.id });
    return;
  }

  const [, runId, platforms] = parts;
  await tgApi(env, "answerCallbackQuery", {
    callback_query_id: callback.id,
    text: platforms === "cancel" ? "Video descartado" : `Publicando en ${platforms}...`,
  });

  const messageId = callback.message.message_id;
  if (platforms === "cancel") {
    await tgApi(env, "editMessageCaption", {
      chat_id: chatId,
      message_id: messageId,
      caption: `🗑️ Video descartado (Run ID: ${runId}). No se publicó en redes.`,
      reply_markup: { inline_keyboard: [] },
    });
    return;
  }

  await tgApi(env, "editMessageCaption", {
    chat_id: chatId,
    message_id: messageId,
    caption: `⏳ Publicación aprobada para: ${platforms} (Run ID: ${runId})...`,
    reply_markup: { inline_keyboard: [] },
  });

  await dispatchWorkflow(env, "publish_video.yml", {
    run_id: runId,
    platforms,
    chat_id: chatId,
  });
}

export default {
  async fetch(request, env) {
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
      console.error("Worker error:", err);
    }

    return new Response("OK", { status: 200 });
  },
};
