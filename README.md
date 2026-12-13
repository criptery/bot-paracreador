# 🎬bot-paranormalV2 — Guía Completa Desde Cero

Bot automatizado para crear, editar y publicar **videos documentales y mitológicos** en formato **Corto (9:16)** para TikTok / YouTube Shorts / Facebook Reels y **Largo (16:9)** para YouTube, controlado directamente desde **Telegram** y ejecutado 100% en la nube con **GitHub Actions + Cloudflare Workers + Remotion Studio + Gemini**.

No necesitas tener tu computadora encendida ni saber programar para usarlo día a día. Esta guía explica **todo paso a paso desde cero**.

---

## 🧭 1. ¿Cómo funciona el sistema?

```text
[Tú en Telegram]
   │  Envías un tema (o usas /ideas) y eliges Tono + Formato + Estilo
   ▼
[Cloudflare Worker (Gratis)]  ───►  Dispara [GitHub Actions]
                                       │
                                       ├─ 1. Investiga el tema en vivo (Google Search Grounding)
                                       ├─ 2. Escribe guion en 4 actos (seguro para TikTok/YouTube)
                                       ├─ 3. Narra con voz fija Alnilam (Gemini 3.8 TTS)
                                       ├─ 4. Genera imágenes (Nano Banana) + fotos reales (Wikipedia)
                                       ├─ 5. Crea mapas satelitales reales (Esri World Imagery)
                                       ├─ 6. Renderiza video con Remotion Studio (respaldo FFmpeg)
                                       └─ 7. Crea miniatura profesional y la envía a tu Telegram
                                       ▼
[Tú en Telegram]
   │  Revisas la vista previa y presionas:
   │  ✅ Publicar en todas | 📺 YouTube | 📘 Facebook | 🎵 TikTok | ❌ Descartar
   ▼
[GitHub Actions (v2_publish.yml)]  ───►  Publica automáticamente en tus canales
```

---

## 🎨 2. Modos de narración, estilos visuales y voz

### Flujo `Deep Research -> Categoría -> 6 Estilos de Guion + Narración`
| Modo | Ideal para | Cómo construye el guion |
| :--- | :--- | :--- |
| **⚡ Todo Auto** (`auto`, *Recomendado*) | Cualquier tema. | Ejecuta síntesis **Deep Research** con Google Search y elige entre **6 arquitecturas orgánicas de guion + narración acoplada** (`🕵️ Thriller In Media Res`, `⏱️ Bitácora Minuto a Minuto`, `🧪 Ensayo de Paradoja`, `🏛️ Efecto Dominó`, `📜 Códice Vivo` o `🖼️ Retrato Íntimo de un Símbolo`) + **Estilo Visual automático**. |
| **🔬 Técnico** (`tecnico`) | Casos OVNI, misterios históricos, ciencia y crónicas. | Narración investigativa ágil con giro revelador. |
| **🔮 Místico** (`mistico`) | Mitología (*Popol Vuh*, dioses, héroes), leyendas e iconos culturales. | Relato 100% inmersivo **sin cuestionar su veracidad**. En **Corto (9:16)** sigue *Gancho → Relato → Legado*; en **Largo (16:9)** añade **funciones políticas, religiosas y sociales**. |

### Estilos visuales activos (todos con Remotion + subtítulos limpios centrados en zona segura)
| Estilo | Descripción |
| :--- | :--- |
| **✨ Auto** (`auto`) | Elige automáticamente entre `cinematic`, `atlas` o `retro16` según el dossier de Deep Research. |
| **🎬 Cinemático + Fotos Reales** (`cinematic`) | Combina fotografías históricas/iconográficas reales libres de derechos (Wikipedia/Wikimedia) con fotografía cinematográfica IA (y si detecta una referencia con copyright, recrea la escena con IA a partir de su descripción). |
| **🗺️ Atlas / Expediente** (`atlas`) | Mapas satelitales reales en doble escala (macro continental + zoom de detalle), radar animado y tarjetas flotantes. |
| **🕹️ Retro 16-bit** (`retro16`) | Pixel art atmosférico estilo SNES con efecto CRT sutil y los mismos subtítulos flotantes limpios (sin recuadros que tapen la imagen). |

> 📸 **Instagram Reels, Posts con Extracto e Historias 24h:** consulta la guía paso a paso en [`GUIA_INSTAGRAM_Y_POSTS.md`](./GUIA_INSTAGRAM_Y_POSTS.md).

### Voz única de canal
- El canal utiliza **siempre la voz `Alnilam`** de Google (**Gemini 3.8 Flash TTS**), variando únicamente la **actuación** entre tono `tecnico` (crónica sobria y ágil) y `mistico` (relato nocturno profundo y constante).
- **Cascada automática de resiliencia:** `gemini-3.8-flash-tts` → `gemini-3.8-flash-lite-tts` → `gemini-2.5-flash-preview-tts` → respaldo `edge-tts` con voz única fija (`es-MX-JorgeNeural`). Nunca mezcla dos voces distintas en un mismo video.

---

## 🧰 3. Cuentas que necesitas antes de empezar

Todas tienen capa gratuita o créditos incluidos:

1. **GitHub** (gratis): aloja el código y ejecuta los videos con GitHub Actions.
2. **Telegram** (gratis): será tu panel de control desde el celular o PC.
3. **Google AI Studio** (`aistudio.google.com`): de aquí obtienes `GEMINI_API_KEY` (para investigación, guion, voz `Alnilam` e imágenes Nano Banana).
4. **Cloudflare** (plan gratis): aloja el `Worker` que conecta tu bot de Telegram con GitHub Actions.
5. **Groq** (`console.groq.com`, gratis — *opcional pero recomendado*): respaldo rápido de guion si Gemini alcanza límite de cuota.
6. *(Opcionales para publicación automática)*:
   - **YouTube:** proyecto en Google Cloud Console con YouTube Data API v3.
   - **Facebook:** Página de Facebook + token de acceso de la página.
   - **TikTok:** App en TikTok for Developers (Content Posting API).

---

## 🚀 4. Instalación paso a paso en la nube (Recomendado)

### Paso 1: Crear tu bot de Telegram
1. Abre Telegram y busca a **`@BotFather`**.
2. Envía `/newbot`, elige un nombre y un usuario terminado en `bot`.
3. Copia el **Token** que te entrega → ese es tu **`TELEGRAM_BOT_TOKEN`**.
4. Busca a **`@userinfobot`** en Telegram, dale `/start` y copia tu número `Id` → ese es tu **`TELEGRAM_CHAT_ID`** (y `ALLOWED_CHAT_ID`).
5. Abre el chat de tu nuevo bot y presiona **Iniciar / Start** una vez para que pueda enviarte mensajes.

### Paso 2: Subir el repositorio a GitHub y crear un Token de GitHub
1. Crea un repositorio (público o privado) en GitHub y sube todos los archivos de este proyecto a la rama `main`.
2. Ve a GitHub → tu foto de perfil (arriba derecha) → **Settings → Developer settings → Personal access tokens → Fine-grained tokens** (o Classic).
3. Crea un token con permiso de **Actions (Read and write)** y **Contents (Read and write)** sobre tu repositorio.
4. Guárdalo a la mano → ese es tu **`GITHUB_TOKEN`** para Cloudflare.

### Paso 3: Configurar los Secretos y Variables en GitHub
En tu repositorio de GitHub ve a:
**Settings → Secrets and variables → Actions**

#### A) Pestaña **Secrets** (claves privadas)

| Secreto | Obligatorio | Para qué sirve |
| :--- | :---: | :--- |
| `GEMINI_API_KEY` | **Sí** *(modo `aistudio`)* | Investigación con Google Search, guion, voz `Alnilam` e imágenes en AI Studio (\$10 USD/mes). |
| `GCP_SA_JSON` | Opcional *(modo `vertex`)* | JSON completo de tu Cuenta de Servicio de Google Cloud para usar **Vertex AI + Cloud TTS** (*GCP Free Credit*). |
| `TELEGRAM_BOT_TOKEN` | **Sí** | Permite a Actions enviarte la miniatura y vista previa a Telegram. |
| `TELEGRAM_CHAT_ID` | **Sí** | Tu ID de chat personal de Telegram. |
| `GROQ_API_KEY` | Recomendado | Respaldo gratuito de LLM para generar guiones. |
| `PEXELS_API_KEY` | Opcional | Fotos/videos reales de respaldo gratis. |
| `PIXABAY_API_KEY` | Opcional | Fotos reales de respaldo gratis. |
| `CF_ACCOUNT_ID` / `CF_API_TOKEN` | Opcional | Respaldo gratuito de generación de imágenes en Cloudflare AI. |
| `HF_TOKEN` | Opcional | Respaldo de imágenes en Hugging Face. |
| `YOUTUBE_CLIENT_ID` | Para publicar en YT | ID de cliente OAuth2 de Google Cloud. |
| `YOUTUBE_CLIENT_SECRET` | Para publicar en YT | Secreto de cliente OAuth2 de Google Cloud. |
| `YOUTUBE_REFRESH_TOKEN` | Para publicar en YT | Refresh Token permanente de tu canal (ver Paso 5). |
| `FB_PAGE_ID` | Para publicar en FB | ID numérico de tu página de Facebook. |
| `FB_PAGE_ACCESS_TOKEN` | Para publicar en FB | Token de larga duración de tu página de Facebook. |
| `TIKTOK_CLIENT_KEY` | Para publicar en TT | Client Key de TikTok Developers. |
| `TIKTOK_CLIENT_SECRET` | Para publicar en TT | Client Secret de TikTok Developers. |
| `TIKTOK_REFRESH_TOKEN` | Para publicar en TT | Refresh Token OAuth de tu cuenta TikTok. |
| `TIKTOK_ACCESS_TOKEN` | Opcional | Access token inicial (se renueva con `TIKTOK_REFRESH_TOKEN`). |

#### B) Pestaña **Variables** (ajustes opcionales — ya tienen buenos valores por defecto)

| Variable | Valor por defecto | Qué controla |
| :--- | :--- | :--- |
| `GOOGLE_AI_BACKEND` | `aistudio` | **`aistudio`** (consume los \$10 USD/mes de AI Studio) o **`vertex`** (consume *GCP Free Credit* vía `GCP_SA_JSON`). Cambia en 5s sin tocar código. |
| `GCP_LOCATION` | `us-central1` | Región de Vertex AI (opcional, `us-central1` recomendado). |
| `GOOGLE_GENMEDIA_MODE` | `nano_banana` | `nano_banana` (solo imágenes IA, ~\$0.25–0.35/video), `veo_hybrid` (1 clip video + imágenes) u `off` (100% gratis). |
| `GEMINI_TTS_VOICE` | `Alnilam` | Voz única fija de Gemini TTS para todos los modos. |
| `GEMINI_TTS_SPEED` | `1.05` | Velocidad de narración (`1.00` normal, `1.05` ágil). |
| `RENDER_ENGINE` | `auto` | `auto` (usa Remotion con respaldo automático FFmpeg), `remotion` o `ffmpeg`. |
| `WATERMARK_TEXT` | `document_ai` | Marca de agua discreta en la esquina del video. |
| `YOUTUBE_PRIVACY` | `private` | Privacidad inicial en YouTube: `private`, `unlisted` o `public`. |
| `TIKTOK_MODE` | `inbox` | `inbox` (envía a borradores/bandeja de TikTok para agregar música/etiqueta IA antes de publicar) o `direct`. |
| `GOOGLE_API_MAX_USD_PER_VIDEO` | `1.10` | Tope de seguridad en USD por video en la API de Google. |

### Paso 4: Desplegar el puente en Cloudflare Workers (Gratis)
1. Entra a [dash.cloudflare.com](https://dash.cloudflare.com/) → **Workers & Pages → Create → Create Worker**.
2. Ponle un nombre (ej. `bot-paranormal-bridge`), dale **Deploy** y luego **Edit code**.
3. Borra el código de ejemplo, pega completo el archivo [`cloudflare_worker/worker.js`](./cloudflare_worker/worker.js) y dale **Deploy**.
4. Ve a **Settings → Variables and Secrets** de tu Worker y agrega estas 6 variables:
   - `TELEGRAM_BOT_TOKEN`: el token de `@BotFather`
   - `ALLOWED_CHAT_ID`: tu `chat_id` numérico (solo tú podrás controlar el bot)
   - `GITHUB_TOKEN`: el token de GitHub del Paso 2
   - `GITHUB_OWNER`: tu usuario de GitHub
   - `GITHUB_REPO`: el nombre exacto de tu repositorio (ej. `bot-paranormalV2`)
   - `GITHUB_BRANCH`: `main`
5. Copia la URL pública de tu Worker (ej. `https://tu-worker.tu-subdominio.workers.dev`) y **conecta el webhook de Telegram** abriendo esta dirección en tu navegador (reemplazando los valores):
   ```text
   https://api.telegram.org/botTU_TELEGRAM_BOT_TOKEN/setWebhook?url=https://TU-WORKER.workers.dev
   ```
   Si el navegador responde `{"ok":true,"result":true,"description":"Webhook was set"}`, **tu bot ya está vivo**.

### Paso 5: Configurar YouTube OAuth2 (para que el token NO caduque cada 7 días)
1. Entra a [Google Cloud Console](https://console.cloud.google.com/), crea o elige un proyecto y activa **YouTube Data API v3**.
2. Ve a **Google Auth Platform → Desarrollo de la marca (Branding)**:
   - Pon nombre de app (ej. `document_ai`), tu Gmail en asistencia y contacto.
   - En **Página principal** y **Política de Privacidad** pega tu URL de Cloudflare Worker con `https://` (ej. `https://tu-worker.tu-subdominio.workers.dev`).
   - En **Dominios autorizados** agrega `tu-subdominio.workers.dev` (sin `https://` y sin espacios). Guarda.
3. Ve a **Público (Audience)** y haz clic en **«Publicar app» → Confirmar**.
   - *Importante:* si la dejas en modo «Prueba», Google caduca tu token cada 7 días. Al pasarla a Producción el token queda permanente (no necesitas enviar a verificación mientras la uses solo con tu cuenta).
4. En **Clientes (Credenciales)** crea un **ID de cliente de OAuth 2.0 (Aplicación web)** y agrega este URI de redireccionamiento autorizado:
   ```text
   https://developers.google.com/oauthplayground
   ```
5. Abre [OAuth 2.0 Playground](https://developers.google.com/oauthplayground/):
   - Clic en el engrane (⚙️) arriba a la derecha → marca **Use your own OAuth credentials** → pega tu Client ID y Client Secret.
   - En **Step 1** (abajo, *Input your own scopes*) pega `https://www.googleapis.com/auth/youtube.upload` → clic en **Authorize APIs**.
   - Inicia sesión con la cuenta de tu canal (si sale aviso *«Google no ha verificado esta app»*, clic en **Configuración avanzada → Ir a … → Continuar**).
   - En **Step 2** clic en **Exchange authorization code for tokens** y copia el **`refresh_token`**.
6. Guarda `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET` y `YOUTUBE_REFRESH_TOKEN` en los **Secrets** de GitHub.

---

## 📱 5. Cómo usar el bot día a día

### Desde Telegram (lo más cómodo)
1. Escribe directamente un tema en el chat de tu bot (o usa `/crear`):
   - Ejemplo técnico: `El incidente OVNI de la Isla de Trindade (Brasil, 1958)`
   - Ejemplo místico: `Los Héroes Gemelos Hunahpú e Ixbalanqué contra Xibalbá`
2. **Paso 1/2:** toca el botón de **Tono y Formato** (`🔬 Técnico` o `🔮 Místico`, `Corto 9:16` o `Largo 16:9`).
3. **Paso 2/2:** toca el **Estilo visual** (`🗺️ Atlas`, `🎬 Cinemático`, `📷 Fotos Reales`, `🕹️ Retro 16-bit` o `🎮 Pixel Art Pokémon`).
4. En **3 a 6 minutos** te llegará a Telegram:
   - La **miniatura profesional** (`thumbnail.jpg`).
   - La **vista previa del video** con duración, voz usada, motor de render y costo estimado.
   - Botones para aprobar: **✅ Publicar en todas**, **📺 YouTube**, **📘 Facebook**, **🎵 TikTok** o **❌ Descartar**.

### Ideas diarias automáticas
- Cada mañana a las **08:00 AM (CDMX)** el workflow `v2_daily_ideas.yml` te envía 3 ideas nuevas (sin repetir historial) listas para generar con un toque.
- También puedes pedirlas cuando quieras enviando `/ideas` o `/ideas mitología maya` en Telegram.

### Música de fondo opcional
- Puedes subir archivos `.mp3` libres de derechos a las carpetas:
  - `assets/music/tecnico/` (para tono técnico)
  - `assets/music/mistico/` (para tono místico)
- Si existen, el bot los mezcla automáticamente a volumen bajo debajo de la narración.

---

## 💻 6. Ejecución local en tu PC (opcional)

Si quieres correr pruebas o generar videos localmente en Windows / Mac / Linux:

### Requisitos locales
- **Python 3.11+**
- **FFmpeg** instalado y disponible en el `PATH`
- *(Opcional)* **Node.js 22+** solo si quieres renderizar con Remotion localmente (`cd studio_remotion && npm install`). Sin Node, el pipeline usa FFmpeg automáticamente.

### Instalación y comandos
```powershell
# 1. Instalar dependencias de Python
pip install -r requirements.txt

# 2. Definir variables mínimas (ejemplo en PowerShell)
$env:GEMINI_API_KEY="tu_clave_aqui"
$env:VISUAL_STYLE="atlas"
$env:NARRATIVE_TONE="tecnico"

# 3. Generar un video completo directamente desde un tema
python -m src.pipeline_v2 build --topic "La Zona del Silencio (Mapimí, Durango, desde 1970)" --no-telegram

# 4. Flujo híbrido manual (planificar -> añadir clips propios en projects/<slug>/media/ -> ensamblar)
python -m src.pipeline_v2 plan "Las Luces de Hessdalen (Noruega, desde 1981)"
python -m src.pipeline_v2 build --project projects/las-luces-de-hessdalen-noruega-desde-1981 --no-telegram

# 5. Consultar presupuesto semanal Google AI Pro
python -m src.pipeline_v2 budget

# 6. Correr todas las pruebas automatizadas
python -m unittest discover -s tests -v
```

---

## 📂 7. Mapa rápido del proyecto

```text
bot-paranormalV2/
├── .github/workflows/
│   ├── v2_generate.yml        # Genera el video completo (Python + Remotion/FFmpeg) y envía a Telegram
│   ├── v2_publish.yml         # Descarga el video aprobado y publica en YouTube / Facebook / TikTok
│   └── v2_daily_ideas.yml     # Envía ideas diarias verificadas a Telegram (cron 08:00 AM CDMX)
├── cloudflare_worker/
│   └── worker.js              # Puente Telegram <-> GitHub Actions + páginas de privacidad/TikTok
├── src/
│   ├── config.py              # Configuración central, voz fija Alnilam y perfiles de respaldo
│   ├── script_gen.py          # Investigación Google Search + guion 4 actos (tecnico y mistico) + filtro TikTok
│   ├── tts_engine.py          # Gemini 3.8 TTS (Alnilam) + cascada 2.5 + respaldo edge-tts + subtítulos
│   ├── visuals_v2.py          # Nano Banana, Wikipedia/Wikimedia (filtro anti-bocetos), Pexels/Pixabay/CF/HF
│   ├── atlas_gfx.py           # Mapas satelitales reales Esri (doble escala) y tarjetas Atlas
│   ├── remotion_bridge.py     # Puente Python -> Remotion Studio (todos los estilos) con respaldo FFmpeg
│   ├── editor_ffmpeg.py       # Motor de renderizado FFmpeg (respaldo y mezcla de audio)
│   ├── branding.py            # Miniaturas profesionales (zona segura 3:4 TikTok) y pantallas de cierre
│   ├── pipeline_v2.py         # Orquestador principal (plan / build / budget)
│   ├── pipeline_publish.py    # Orquestador de publicación multiplataforma
│   └── publishers/            # Integraciones con YouTube, Facebook y TikTok
├── studio_remotion/           # Proyecto Remotion (React/TypeScript) para gráficos y subtítulos cinéticos
├── assets/music/              # Música de fondo opcional (tecnico/ y mistico/)
└── tests/
    └── test_v2_pipeline.py    # Suite de pruebas unitarias y smoke tests
```

---

## 🛠️ 8. Solución rápida de problemas frecuentes

- **YouTube devuelve `invalid_grant: Token has been expired or revoked`:**
  Tu app en Google Cloud estaba en modo *Prueba* (caduca cada 7 días). Sigue el **Paso 5** para pasarla a **Producción**, genera un nuevo `refresh_token` en OAuth Playground y actualiza el secreto `YOUTUBE_REFRESH_TOKEN` en GitHub.
- **TikTok muestra aviso de Normas de la Comunidad:**
  El guion ya evita palabras sensibles automáticas (*sangre*, *muertes masivas*, etc.). Además, al publicar desde la bandeja de entrada (`TIKTOK_MODE=inbox`), activa siempre el interruptor de TikTok **«Contenido generado por IA»**.
- **La voz no suena como `Alnilam`:**
  Revisa en GitHub → **Settings → Variables** que `GEMINI_TTS_VOICE` esté vacía o en `Alnilam`, y verifica en los logs de Actions que tu `GEMINI_API_KEY` tenga saldo/cuota activa.
- **Remotion falla en un render:**
  No pierdes el video: el pipeline detecta el fallo y ensambla automáticamente el mismo video usando **FFmpeg**.
- **Más detalles sobre créditos de Google AI Pro y Colab GPU:** consulta [`GUIA_GOOGLE_AI_PRO.md`](./GUIA_GOOGLE_AI_PRO.md).
