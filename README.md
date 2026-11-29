# Bot Generador `document_ai` (Cortos 9:16 y Largos 16:9)

Pipeline 100 % gratuito y automatizado para generar videos documentales en **3 estilos** (`retro16`, `real` con fotos verificadas y `pokemon` estilo Game Boy / GBA) y **2 formatos** (**Cortos 9:16** $\le 3\text{ min}$ y **Largos 16:9**), con marca de agua `document_ai`, miniatura automática, animación final (outro + CTA) y descripciones optimizadas por red social.

## Arquitectura del flujo

1. Envías un tema al bot de Telegram (`/crear La casa de los lamentos` o texto directo).
2. El **Cloudflare Worker** (`cloudflare_worker/worker.js`, plan gratuito) recibe el webhook y dispara `.github/workflows/generate_video.yml`.
3. **GitHub Actions** ejecuta:
   - Guion y metadatos (`Groq API` o `Gemini API` gratis).
   - Voz neuronal y marcas de tiempo (`edge-tts`).
   - Imágenes **retro pixel art** (`Cloudflare Workers AI` / `Pollinations.ai` / `Picsum` + cuantización de paleta 16-bit + scanlines CRT + generador procedural offline).
   - Edición con **FFmpeg**: animación Ken Burns, subtítulos `.ass` sincronizados, música ambiental con *ducking* automático y límite $\le 172\text{ s}$ para YouTube Shorts.
4. El video final se guarda como Artifact en GitHub (`video-bundle-<run_id>`) y recibes una vista previa en **Telegram** con botones:
   - `✅ Publicar en todas` | `📺 YouTube` | `📘 Facebook` | `🎵 TikTok` | `❌ Descartar`
5. Al pulsar un botón, el Worker dispara `.github/workflows/publish_video.yml`, que descarga el Artifact aprobado y lo publica en las plataformas elegidas.

---

## Estructura del repositorio en GitHub

Todo el contenido de la carpeta del proyecto (`bot-paranormal`) debe subirse tal cual a la raíz de tu repositorio en GitHub:

```text
├── .github/workflows/
│   ├── generate_video.yml      # Workflow Fase 1: generación + vista previa
│   └── publish_video.yml       # Workflow Fase 2: publicación aprobada
├── cloudflare_worker/
│   ├── worker.js               # Puente Telegram <-> GitHub Actions
│   └── wrangler.toml
├── src/
│   ├── config.py               # Variables de entorno y límites Shorts
│   ├── script_gen.py           # Guion + título/descripción/hashtags (Groq/Gemini)
│   ├── tts_subs.py             # Voz edge-tts + subtítulos .ass palabra a palabra
│   ├── visuals.py              # Retro pixel art 16-bit + fallback procedural
│   ├── editor_ffmpeg.py        # Ken Burns, música con ducking, cap <= 172s
│   ├── telegram_client.py      # Mensajes y botones inline de aprobación
│   ├── pipeline_generate.py    # CLI Fase 1
│   ├── pipeline_publish.py     # CLI Fase 2
│   └── publishers/
│       ├── youtube.py          # YouTube Data API v3 (#Shorts)
│       ├── facebook.py         # Meta Graph API (Página)
│       └── tiktok.py           # TikTok Content Posting API v2
├── assets/music/               # (Opcional) Pistas CC0 .mp3 para música de fondo
├── tests/test_pipeline.py
├── .gitignore                  # Evita subir Api_k_groq.txt, temp/, output/ y .mp4
├── generador.py                # Wrapper local compatible
└── requirements.txt
```

> **Importante:** `.gitignore` ya bloquea `Api_k_groq.txt`, `temp/`, `output/` y `*.mp4` para que no subas tus claves ni videos temporales a GitHub por accidente.

---

## ¿Dónde se ejecuta cada paso?

- **En GitHub (navegador web):** subir el repositorio, configurar *Secrets* y *Variables* en `Settings -> Secrets and variables -> Actions`, y ver/probar workflows en la pestaña **Actions**.
- **En tu PC (PowerShell / Terminal) o desde el panel web de Cloudflare:** desplegar el Cloudflare Worker (`cloudflare_worker/worker.js`) y registrar el webhook de Telegram. *(Si no quieres instalar Node.js en tu PC, puedes crear el Worker directo en el navegador web de Cloudflare pegando el código de `cloudflare_worker/worker.js`).*

---

## Cómo conseguir cada Secret y Variable

### Bloque 1: Telegram (Obligatorio)

1. **`TELEGRAM_BOT_TOKEN`**
   - En Telegram busca a `@BotFather`, envía `/newbot`, elige un nombre y un usuario terminado en `bot`.
   - `@BotFather` te entregará el token (ej. `1234567890:AAH...`).
2. **`TELEGRAM_CHAT_ID`** (y `ALLOWED_CHAT_ID` en el Worker, es el mismo número)
   - En Telegram busca a `@userinfobot` y envíale `/start` (o cualquier mensaje).
   - Te responderá con tu `Id` numérico (ej. `987654321`).
   - Luego abre una conversación con **tu propio bot** y presiona **Iniciar** (`/start`) para que tenga permiso de enviarte mensajes.
3. **`TELEGRAM_SECRET_TOKEN`** *(solo en Cloudflare Worker y webhook)*
   - No se obtiene de ningún sitio: **lo inventas tú** (ej. `mi_clave_bot_2026_segura`). Sirve para verificar que las peticiones al Worker realmente vienen de Telegram.

---

### Bloque 2: Inteligencia Artificial y Visuales

4. **`GROQ_API_KEY`** *(Obligatorio)*
   - Entra a [console.groq.com](https://console.groq.com), inicia sesión gratis $\rightarrow$ **API Keys** $\rightarrow$ **Create API Key**.
5. **`GEMINI_API_KEY`** *(Opcional, respaldo gratis de guiones)*
   - Entra a [aistudio.google.com](https://aistudio.google.com) $\rightarrow$ **Get API key** $\rightarrow$ **Create API key**.
6. **`CF_ACCOUNT_ID` y `CF_API_TOKEN`** *(Opcional, para imágenes IA Flux gratis)*
   - Entra al panel de [dash.cloudflare.com](https://dash.cloudflare.com) (plan gratuito).
   - **Account ID**: aparece en la barra lateral derecha dentro de **Workers & Pages** (o en la URL de tu cuenta).
   - **API Token**: ve a **My Profile $\rightarrow$ API Tokens $\rightarrow$ Create Token**, usa la plantilla **Workers AI** (permiso `Workers AI: Read`).
7. **`PEXELS_API_KEY` y `PIXABAY_API_KEY` / `VISUAL_MODE`** *(Opcional, fotos reales sin copyright)*
   - Por defecto `VISUAL_MODE=hybrid` combina **fotos reales libres de derechos** (Openverse CC0, Wikimedia Dominio Público y opcionalmente Pexels/Pixabay si agregas sus claves gratuitas) convertidas a **pixel art 16-bit**, alternándolas con ilustraciones IA.
   - Puedes cambiar la variable de repositorio `VISUAL_MODE` a `real` (prioriza fotos reales sin copyright) o `ai` (prioriza generación IA).

---

### Bloque 3: GitHub (Para que el Worker dispare los Actions)

7. **`GITHUB_OWNER`** y **`GITHUB_REPO`** *(solo en el Cloudflare Worker)*
   - Si tu repositorio es `https://github.com/juanperez/bot-paranormal`:
     - `GITHUB_OWNER` = `juanperez`
     - `GITHUB_REPO` = `bot-paranormal`
8. **`GITHUB_TOKEN`** *(solo en el Cloudflare Worker)*
   - En GitHub ve a tu foto de perfil $\rightarrow$ **Settings** $\rightarrow$ **Developer settings** $\rightarrow$ **Personal access tokens $\rightarrow$ Fine-grained tokens** $\rightarrow$ **Generate new token**.
   - En **Repository access** elige **Only select repositories** $\rightarrow$ selecciona tu repo (`bot-paranormal`).
   - En **Repository permissions** marca **Actions: Read and write**.
   - Copia el token generado (`github_pat_...`).

---

### Bloque 4: Publicación en Redes Sociales (Opcional hasta que quieras publicar)

> Puedes probar todo el flujo (Telegram $\rightarrow$ GitHub Actions $\rightarrow$ vista previa en Telegram) sin configurar ninguna red social todavía.

9. **YouTube (`YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`)**
   - Ve a [console.cloud.google.com](https://console.cloud.google.com) $\rightarrow$ crea un proyecto gratis.
   - Ve a **APIs y servicios $\rightarrow$ Biblioteca**, busca **YouTube Data API v3** y habilítala.
   - Ve a **Pantalla de consentimiento de OAuth** (tipo *Externo*, agrega tu correo en *Usuarios de prueba* si está en modo Prueba).
   - Ve a **Credenciales $\rightarrow$ Crear credenciales $\rightarrow$ ID de cliente de OAuth** $\rightarrow$ tipo **Aplicación de escritorio** (o Web si usas OAuth Playground). Ahí obtienes `Client ID` y `Client Secret`.
   - Para sacar el **`YOUTUBE_REFRESH_TOKEN`** una sola vez:
     - En [developers.google.com/oauthplayground](https://developers.google.com/oauthplayground) (si creaste credencial tipo *Aplicación web* con URI de redirección `https://developers.google.com/oauthplayground`): haz clic en el ícono de engranaje (arriba derecha), marca **Use your own OAuth credentials**, pega `Client ID` y `Client Secret`, selecciona el scope `https://www.googleapis.com/auth/youtube.upload`, autoriza con tu canal de YouTube y haz clic en **Exchange authorization code for tokens** $\rightarrow$ copia el `Refresh token`.
   - Variable de repositorio `YOUTUBE_PRIVACY`: pon `private` (por defecto), `unlisted` o `public` (nota: proyectos en modo prueba de Google Cloud suben en privado hasta pasar la verificación gratuita de YouTube).

10. **Facebook Página (`FB_PAGE_ID`, `FB_PAGE_ACCESS_TOKEN`)**
    - Requiere tener una **Página de Facebook** (la API no publica en perfiles personales).
    - **`FB_PAGE_ID`**: entra a tu Página de Facebook $\rightarrow$ **Información $\rightarrow$ Transparencia de la página** (o en la URL / configuración de la página) para copiar el ID numérico de la página.
    - **`FB_PAGE_ACCESS_TOKEN`**:
      1. Ve a [developers.facebook.com](https://developers.facebook.com) $\rightarrow$ **Mis apps $\rightarrow$ Crear app** (tipo *Business* / *Negocios*).
      2. Entra a **Herramientas $\rightarrow$ Explorador de la API Graph**.
      3. Selecciona tu App, en **Permisos** agrega `pages_manage_posts` y `pages_read_engagement`, genera el token de usuario y luego en el desplegable **Usuario o página** selecciona tu Página de Facebook.
      4. En el **Depurador de tokens de acceso** (*Access Token Debugger*), haz clic en **Extender token de acceso** para obtener un token de página de larga duración.

11. **TikTok (`TIKTOK_ACCESS_TOKEN`, `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REFRESH_TOKEN`)**
    - Ve a [developers.tiktok.com](https://developers.tiktok.com) $\rightarrow$ crea una app y activa el producto **Content Posting API** (scopes `video.upload` para borradores en bandeja, o `video.publish` para publicación directa tras revisión).
    - Copia `Client Key` y `Client Secret` de la app.
    - Completa el flujo OAuth una vez para obtener `access_token` y `refresh_token` y guárdalos en los Secrets de GitHub.
    - Variable `TIKTOK_MODE`: deja `inbox` (sube como borrador listo en tu app TikTok sin requerir aprobación de `video.publish`) o `direct` si ya te aprobaron publicación directa.

---

## Paso a paso para ponerlo en marcha

### Paso 1: Subir el proyecto a GitHub
Sube toda esta carpeta a un repositorio nuevo en GitHub (público = minutos de Actions ilimitados; privado = 2,000 min/mes gratis).

### Paso 2: Cargar Secrets y Variables en GitHub
En tu repositorio ve a **Settings $\rightarrow$ Secrets and variables $\rightarrow$ Actions**:
- En **Secrets**: agrega `GROQ_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (y los opcionales de Gemini, Cloudflare, YouTube, Facebook y TikTok cuando los tengas).
- En **Variables** (opcional): `YOUTUBE_PRIVACY` (`private`/`public`) y `TIKTOK_MODE` (`inbox`/`direct`).

### Paso 3: Desplegar el Cloudflare Worker

#### Opción A: Desde tu PC (PowerShell, requiere Node.js instalado)
Abre PowerShell dentro de la carpeta `cloudflare_worker` de tu proyecto:
```powershell
cd c:\Users\Colibecas\Desktop\bot-paranormal\cloudflare_worker
npx wrangler login
npx wrangler deploy
```
Luego guarda los secretos del Worker (te pedirá pegar cada valor en la consola):
```powershell
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put TELEGRAM_SECRET_TOKEN
npx wrangler secret put ALLOWED_CHAT_ID
npx wrangler secret put GITHUB_TOKEN
npx wrangler secret put GITHUB_OWNER
npx wrangler secret put GITHUB_REPO
```

#### Opción B: Sin instalar nada (directo en la web de Cloudflare)
1. Entra a [dash.cloudflare.com](https://dash.cloudflare.com) $\rightarrow$ **Workers & Pages $\rightarrow$ Create $\rightarrow$ Create Worker**.
2. Ponle nombre (ej. `telegram-video-bot-bridge`) $\rightarrow$ **Deploy** $\rightarrow$ **Edit code**.
3. Pega todo el contenido de `cloudflare_worker/worker.js` y pulsa **Deploy**.
4. Ve a **Settings $\rightarrow$ Variables and Secrets** del Worker y agrega:
   - `TELEGRAM_BOT_TOKEN` (Secret)
   - `TELEGRAM_SECRET_TOKEN` (Secret)
   - `ALLOWED_CHAT_ID` (Secret)
   - `GITHUB_TOKEN` (Secret)
   - `GITHUB_OWNER` (Variable o Secret)
   - `GITHUB_REPO` (Variable o Secret)
   - `GITHUB_BRANCH` = `main`

### Paso 4: Conectar Telegram con tu Worker (`setWebhook`)
Ejecuta este comando **en PowerShell de tu PC** (reemplazando los valores entre `<...>`):

```powershell
$body = @{
    url = "https://<tu-worker>.workers.dev"
    secret_token = "<TU_TELEGRAM_SECRET_TOKEN>"
} | ConvertTo-Json

Invoke-RestMethod -Method Post `
  -Uri "https://api.telegram.org/bot<TU_TELEGRAM_BOT_TOKEN>/setWebhook" `
  -ContentType "application/json" `
  -Body $body
```
*(Si devuelve `ok: True`, ¡ya está conectado!)*

### Paso 5: Probar
1. También puedes probar GitHub Actions directo sin el bot desde GitHub $\rightarrow$ pestaña **Actions** $\rightarrow$ **Generate Retro Pixel-Art Video** $\rightarrow$ **Run workflow**.
2. O desde Telegram envía a tu bot: `/crear El misterio del faro de las islas Flannan`.

---

## Música de fondo personalizada (opcional)

Si colocas pistas `.mp3` libres de copyright (CC0) dentro de `assets/music/` y las subes al repo, el editor elegirá una al azar y bajará su volumen automáticamente cuando hable el narrador (*ducking*). Si esa carpeta está vacía, genera un dron ambiental retro con FFmpeg.

---

## Ejecución local y pruebas (en tu PC)

```powershell
pip install -r requirements.txt
$env:GROQ_API_KEY="tu_clave"
python generador.py "El misterio del faro de las islas Flannan"
```

Para ejecutar las pruebas unitarias e integración con FFmpeg:
```powershell
python -m unittest discover -s tests -v
```
